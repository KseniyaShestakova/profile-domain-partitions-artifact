"""Original PRICE statistics, features and checkpoint; online PG input, shared executor.

Only the database/SQL transport and CPU placement are adapters. Published column
types and all four statistics generators are used without changing their source.
"""
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
import time
import numpy as np
from common import ROOT, OPS


class Estimator:
    def __init__(self, tables, domains, training, directory, config):
        start = time.perf_counter()
        import torch
        import psycopg2
        self.torch = torch
        torch.set_num_threads(1)
        self.dataset = os.environ['PRICE_SHARED_DATASET']
        self.integer_columns = {t:{c for c in frame if np.issubdtype(frame[c].dtype,np.integer)}
                                for t,frame in tables.items()} if self.dataset in ('skew','skew2') else {}
        name = ('imdb' if self.dataset in ('imdb_full','imdb_1pct') else
                'tpc_h' if self.dataset.startswith('tpch_') else self.dataset)
        vendor = ROOT / 'full_scale_benchmark/vendor/PRICE'
        source = directory / 'original_source'
        source.mkdir()
        for folder in ('setup', 'model', 'utils'):
            shutil.copytree(vendor / folder, source / folder, ignore=shutil.ignore_patterns('__pycache__'))
        stats = source / 'datas/statistics/test' / name
        stats.mkdir(parents=True)
        usage = 'pretrain' if name in ('financial','tpc_h') else 'test'
        metadata = (Path(config['column_metadata']).resolve() if config.get('column_metadata') else
                    vendor / 'datas/statistics' / usage / name / 'abbrev_col_type.pkl')
        shutil.copy2(metadata, stats / metadata.name)
        meta = pickle.loads(metadata.read_bytes())
        self.alias = meta['abbrev']
        self.table_names = {t: ('order1' if name=='financial' and t=='orders' else t.lower()) for t in tables}
        self.columns = {t: {c: c.lower() for c in frame} for t, frame in tables.items()}
        if name=='financial' and 'district' in self.columns:
            self.columns['district']['A1']='district_id'
        data = source / 'datas/datasets' / name
        data.mkdir(parents=True)
        self.pg = psycopg2.connect(os.environ['PRICE_SHARED_PG_DSN'])
        self.pg.autocommit = True
        ddl = []
        components = {}
        tick = time.perf_counter()
        with self.pg.cursor() as cur:
            cur.execute('SET max_parallel_workers_per_gather=0')
            cur.execute("SET statement_timeout='300s'")
            cur.execute('SELECT count(*) FROM pg_tables WHERE schemaname=\'public\'')
            if cur.fetchone()[0]:
                raise RuntimeError('Refusing to overwrite an existing canonical PRICE database')
            for table, original in tables.items():
                frame = original.rename(columns=self.columns[table]).copy()
                if name == 'stats':
                    for column in frame:
                        if column in ('creationdate', 'date'):
                            frame[column] = frame[column] / 1e6 - 28800
                target_table = self.table_names[table]
                path = data / (target_table + '.csv')
                frame.to_csv(path, sep='|', index=False, na_rep='NULL')
                definition = 'create table ' + target_table + ' (\n' + ',\n'.join(c + ' double precision' for c in frame) + '\n);'
                ddl += [definition, "\\copy " + target_table + " from '" + path.name + "' with (format csv, delimiter '|', header true, null 'NULL');"]
                cur.execute(definition)
                with path.open() as stream:
                    cur.copy_expert('COPY ' + target_table + " FROM STDIN WITH (FORMAT CSV, DELIMITER '|', HEADER TRUE, NULL 'NULL')", stream)
            cur.execute('ANALYZE')
        (data / ('postgres_create_' + name + '.sql')).write_text('\n'.join(ddl) + '\n')
        components['canonical_conversion_pg_load_analyze_seconds'] = time.perf_counter() - tick
        # Enumerate schema join pairs, rather than only published workload edges:
        # the shared DP optimizer also asks for FK/FK subplans without their PK.
        workload = source / 'datas/workloads/test' / name
        workload.mkdir(parents=True)
        joins = []
        for roles in domains.values():
            roles = [(self.table_names[t], self.columns[t][c]) for t, c in roles if self.columns[t][c] in meta['col_type'][self.alias[self.table_names[t]]]['ctn']]
            for i, (left, column) in enumerate(roles):
                for right, key in roles[i+1:]:
                    if left == right:
                        continue
                    a, b = self.alias[left.lower()], self.alias[right.lower()]
                    joins.append(f'select count(*) from {left.lower()} {a}, {right.lower()} {b} where {a}.{column.lower()} = {b}.{key.lower()};||1||1')
        (workload / 'workloads.sql').write_text('\n'.join(joins) + '\n')
        from reproduction.repro_paths import executable, portable_path
        python = config.get('statistics_python') or executable('statistics_python')
        for stage in ('histogram', 'summary', 'fanout', 'size'):
            tick = time.perf_counter()
            command = [str(python), str(source / ('utils/statistics/gen_' + stage + '.py')), '--db', name, '--usage', 'test']
            if stage != 'size':
                command += ['--bs', '40']
            with (directory / (stage + '.log')).open('w') as log:
                subprocess.run(command, cwd=source, stdout=log, stderr=subprocess.STDOUT, check=True)
            components[stage + '_seconds'] = time.perf_counter() - tick
            filename = stage + ('40' if stage != 'size' else '') + '.pkl'
            shutil.copy2(stats / ('gen_' + filename), stats / filename)
        sys.path[:0] = [str(source), str(source / 'setup')]
        spec = importlib.util.spec_from_file_location('original_price_features_' + name, source / 'setup/features_tool.py')
        feature_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(feature_module)
        from model.encoder import RegressionModel
        from utils.model.padding import features_padding
        self.features = feature_module.Sql2Feature(name, 40, 'test')
        self.padding = features_padding
        checkpoint = vendor / 'results/model_params.pth'
        self.model = RegressionModel(1, 2, 2, 1, 40, 4, 43, 512, 1024, 1, 256, 6, 8, .2)
        weights = torch.load(checkpoint, map_location='cpu')
        self.model.load_state_dict({k.removeprefix('module.'): v for k, v in weights.items()}, strict=True)
        self.model.eval()
        with self.pg.cursor() as cur:
            cur.execute("SELECT * FROM pg_stats WHERE schemaname='public'")
            pg_stats = cur.fetchall()
            cur.execute("SELECT relname,reltuples,relpages FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind='r'")
            pg_relations = cur.fetchall()
        pgfile = directory / 'postgres_statistics.pkl'
        pgfile.write_bytes(pickle.dumps(dict(pg_stats=pg_stats, pg_class=pg_relations, ddl=ddl), pickle.HIGHEST_PROTOCOL))
        required = [stats / f for f in ('histogram40.pkl', 'fanout40.pkl', 'summary40.pkl', 'size.pkl', 'abbrev_col_type.pkl')]
        files = required + [checkpoint, pgfile]
        if self.integer_columns:
            transport = directory / 'integer_column_transport.json'
            transport.write_text(json.dumps({t:sorted(columns) for t,columns in self.integer_columns.items()},sort_keys=True)+'\n')
            files.append(transport)
        self.metrics = dict(preprocessing_seconds=time.perf_counter() - start,
            column_metadata_source=str(metadata),
            column_metadata_kind='supplied_schema' if config.get('column_metadata') else 'published',
            serialized_state_bytes=sum(p.stat().st_size for p in files),
            state_files={portable_path(p): dict(bytes=p.stat().st_size, sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in files},
            preprocessing_components=components, pretrained_training_seconds=None,
            pretraining_note='Published pretrained checkpoint; pretraining not rerun and not counted as zero.',
            state_size_kind='Unique original PRICE statistics + published checkpoint + exported PostgreSQL pg_stats, relation statistics and DDL; PG runtime/catalog overhead not isolated; base data excluded like other estimators.',
            config='Original fixed column metadata, four unchanged upstream statistics generators, SQL features, padding and checkpoint. CPU single thread; online PG EXPLAIN input, PG estimated singletons, no oracle counts or cached query estimates. Canonical common data; STATS dates converted to original numeric epoch convention. Schema join-pair fanouts cover DP subplans.')
        if self.dataset in ('skew','skew2'):
            self.metrics['sql_transport']='Exact >=n AND <n+1 to =n normalization on integer-typed SKEW columns; original DuckDB workload unchanged; no PRICE source or model changes'

    def statement(self, query):
        sources, conditions, seen = [], [], {}
        for table, columns, axes, predicates in query[0]:
            if self.dataset in ('skew','skew2'):
                from adapters.price_sql_transport import singleton_integer_ranges
                predicates=singleton_integer_ranges(predicates,self.integer_columns[table])
            alias = self.alias[self.table_names[table]]
            sources.append(self.table_names[table] + ' ' + alias)
            for column, axis in zip(columns, axes):
                ref = alias + '.' + self.columns[table][column]
                if axis in seen:
                    conditions.append(ref + ' = ' + seen[axis])
                else:
                    seen[axis] = ref
            for column, op, value in predicates:
                if self.dataset == 'stats' and column.lower() in ('date', 'creationdate'):
                    value = value / 1e6 - 28800
                conditions.append(alias + '.' + self.columns[table][column] + ' ' + OPS[op] + ' ' + repr(float(value)))
        return 'select count(*) from ' + ', '.join(sources) + ' where ' + (' and '.join(conditions) or 'true')

    def estimate(self, query):
        statement = self.statement(query)
        with self.pg.cursor() as cur:
            cur.execute('EXPLAIN (FORMAT JSON) ' + statement)
            plan = cur.fetchone()[0][0]['Plan']
        while plan.get('Node Type') in ('Aggregate', 'Gather', 'Finalize Aggregate'):
            plan = plan['Plans'][0]
        pg_estimate = float(plan['Plan Rows'])
        if len(query[0]) == 1:
            return pg_estimate
        if any(op is np.not_equal for _, _, _, ps in query[0] for _, op, _ in ps):
            raise NotImplementedError('Original PRICE features do not support !=')
        result = self.features.create_sql_features(statement)
        if result is None:
            raise NotImplementedError('Original PRICE requires an acyclic join graph')
        data, nj, nf, nt, nc = result
        if nc == 0:
            data = (*data[:3], self.torch.empty(0))
        inputs, masks = self.padding(40, 4, 43, [data], [nj], [nf], [nt], [nc])
        for obj in (self.model, self.model.scale_embedding, self.model.filter_embedding):
            obj.n_join_col, obj.n_fanout, obj.n_table, obj.n_filter_col = nj, nf, nt, nc
        torch = self.torch
        with torch.no_grad():
            prediction = self.model(inputs[0].float().unsqueeze(0), torch.tensor([[math.log(pg_estimate + 1) + 1]]), masks[0].unsqueeze(0), *[torch.tensor([[float(v)]]) for v in (nj, nf, nt, nc)]).item()
        return max(0., math.exp(prediction - 1) - 1)

    def close(self):
        self.pg.close()
