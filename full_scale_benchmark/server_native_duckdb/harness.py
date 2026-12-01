"""Fresh model construction and native DuckDB online measurements."""
import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import random
import sys
import time
import traceback

from protocol import ROOT, save, sha


def run(args, job, manifest, attempt):
    # Invoked by the original recipe after it has installed its estimator factory.
    import duckdb
    import numpy as np
    import run_one
    from common import full, sql, qerror
    import native_optimizer as native
    from native_duckdb.indexed_executor import configure
    initial_connection = native.connection
    random.seed(17)
    np.random.seed(17)
    directory = attempt / 'measurement'
    directory.mkdir(exist_ok=False)
    path = directory / 'result.json'
    record = dict(dataset=job['dataset'], method=job['method'], status='building',
                  rows=[], metrics={}, configuration=manifest['protocol'],
                  package_manifest_sha256=sha(Path(os.environ['CARDEST_NATIVE_MANIFEST'])),
                  timing_scope='Fresh all-connected-subplan estimation/transport + native prepare + DuckDB execution; warmup excluded',
                  preprocessing_scope='Fresh server model construction; pretrained PRICE weights disclosed separately')
    save(path, record)
    model = db = None
    timeout_seconds = int(manifest['protocol'].get('query_timeout_seconds', 60))
    try:
        if job['dataset'] == 'skew':
            tables, domains, queries, compiled = load_skew(manifest)
        else:
            tables, domains, queries, compiled, *_ = full.bench.study.load(job['dataset'])
        identities = [dict(index=i, sql=sql(q), truth=int(queries[i]['truth'])) for i, q in enumerate(compiled)]
        if identities != manifest['datasets'][job['dataset']]['queries']:
            raise ValueError('Loader differs from frozen workload')
        retry_spec, previous_rows = None, {}
        completion_spec, completion_rows = None, {}
        if os.environ.get('CARDEST_NATIVE_COMPLETION_SPEC'):
            from completion_resume import load
            completion_limit=int(os.environ.get('CARDEST_NATIVE_LIMIT','0'))
            completion_spec,completion_rows=load(os.environ['CARDEST_NATIVE_COMPLETION_SPEC'],
                identities[:completion_limit] if completion_limit else identities,job)
            record['completion_resume']=completion_spec
        if os.environ.get('CARDEST_NATIVE_RETRY_SPEC'):
            from timeout_retry import load_retry
            retry_limit = int(os.environ.get('CARDEST_NATIVE_LIMIT', '0'))
            retry_spec, previous_rows = load_retry(os.environ['CARDEST_NATIVE_RETRY_SPEC'],
                identities[:retry_limit] if retry_limit else identities, job)
            record['timeout_retry'] = retry_spec
            record['retained_query_timeout_seconds'] = retry_spec['source_timeout_seconds']
        record['total_query_count'] = len(compiled)
        record['source_rows'] = {t: len(df) for t, df in tables.items()}
        training = full.training_filters(compiled, tables) if job['dataset'] != 'skew' else {}
        db = duckdb.connect()
        db.execute('SET threads=1')
        db.execute("SET memory_limit='8GB'")
        for table, frame in tables.items():
            db.register('input_frame', frame)
            db.execute('CREATE TABLE "' + table + '" AS SELECT * FROM input_frame')
            db.unregister('input_frame')
        db.execute('ANALYZE')
        config = dict(job['configuration'], db=db, dataset=job['dataset'],
                      walks=1000, training_rows=100000, preprocess_repeats=0)
        # run_one normally parses TABLE=ROWS options before invoking constructors.
        config['table_rows'] = dict(config.get('table_rows', {}))
        config['table_rows'].update(dict(x.split('=', 1) for x in config.get('table_sample_rows', [])))
        with ExitStack() as stack:
            started = time.perf_counter()
            if job.get('direct') or job['dataset'] == 'skew':
                model = direct_model(job, tables, domains, compiled, directory, config, stack, record, manifest)
            else:
                model = run_one.adapter(args.method)(tables, domains, training, directory, config)
            if job['dataset'] == 'imdb_full' and job['method'] in ('bayescard', 'deepdb', 'deepdb_python'):
                from native_duckdb.pk_bridge import ImdbPKBridge
                model = ImdbPKBridge(model, tables)
            if job['method'] in ('conditional', 'serial_voptimal'):
                compact(model, directory, domains)
            if hasattr(model, 'close'):
                stack.callback(model.close)
            record['model_construction_and_load_seconds'] = time.perf_counter() - started
            record['metrics'] = model.metrics
            if job['dataset'] == 'skew':
                original_connection = native.connection
                def indexed(original):
                    connection = original_connection(original)
                    if 'index_treatment' not in connection.metadata:
                        indexes = []
                        for table in ('r', 's', 't'):
                            name = 'cardest_join_' + table + '_k'
                            connection.query(f'CREATE INDEX "{name}" ON "{table}"("k")')
                            indexes.append(dict(table=table, column='k', name=name, unique=False))
                        actual = connection.query('SELECT index_name, table_name, is_unique FROM duckdb_indexes() ORDER BY index_name')
                        if actual != [(x['name'], x['table'], 'false') for x in indexes]:
                            raise ValueError('SKEW index catalog mismatch')
                        connection.metadata['index_treatment'] = dict(mode='pk_fk', indexes=indexes,
                            catalog_verified=True, note='SKEW has no natural PK/FK; nonunique ART on each repeated join key; no synthetic keys')
                    return connection
                native.connection = indexed
            else:
                configure(job['dataset'], 'pk_fk')
            # Loading, ANALYZE and index construction finish before the warmup.
            native.connection(db)
            record['status'] = 'running'
            save(path, record)
            limit = int(os.environ.get('CARDEST_NATIVE_LIMIT', '0'))
            for index, query in enumerate(compiled):
                if limit and index >= limit:
                    break
                if retry_spec and index not in retry_spec['indices']:
                    record['rows'].append(previous_rows[index])
                    continue
                if index in completion_rows and len(completion_rows[index]['end_to_end'])==3:
                    record['rows'].append(completion_rows[index])
                    continue
                row = dict(identities[index], warmups=[], end_to_end=[], error=None, estimate=None,
                           ce_error=None, estimation_values=[], estimation_timings=[])
                retained_repetitions=set()
                if index in completion_rows:
                    row=completion_rows[index]
                    retained_repetitions={s['repetition'] for s in row['warmups']+row['end_to_end']}
                row['query_timeout_seconds'] = timeout_seconds
                if retry_spec:
                    row['supersedes'] = dict(source=retry_spec['source'],
                                            source_sha256=retry_spec['source_sha256'], index=index)
                record['rows'].append(row)
                if hasattr(model, 'set_query_sql'):
                    model.set_query_sql(queries[index]['sql'], len(query[0]))
                # Retain the paper's separate full-query CE measurement as well
                # as the new all-subplan end-to-end measurement. Never reuse CE
                # predictions for native planning.
                try:
                    if not (row.get('estimate') is not None and len(row['estimation_values'])==3):
                        model.estimate(query)
                    for _ in range(3-len(row['estimation_values'])):
                        started = time.perf_counter()
                        value = float(model.estimate(query))
                        elapsed = time.perf_counter() - started
                        if not math.isfinite(value) or value < 0:
                            raise ValueError('Invalid standalone cardinality')
                        row['estimation_values'].append(value)
                        row['estimation_timings'].append(elapsed)
                    import statistics
                    row['estimate'] = statistics.median(row['estimation_values'])
                    row['estimation_seconds'] = statistics.median(row['estimation_timings'])
                    row['qerror'] = qerror(row['estimate'], row['truth'])
                except Exception:
                    row['ce_error'] = traceback.format_exc()
                # A failed attempt does not erase other repetitions or queries.
                for repetition in range(-1, 3):
                    if repetition in retained_repetitions:
                        continue
                    try:
                        measured = native.execute(db, query, model, row['truth'], timeout_seconds)
                        measured['repetition'] = repetition
                        measured['timed'] = repetition >= 0
                        measured['query_timeout_seconds'] = timeout_seconds
                    except Exception:
                        error = traceback.format_exc()
                        measured = dict(status='failed_or_timeout', repetition=repetition,
                                        timed=repetition >= 0, error=error,
                                        query_timeout_seconds=timeout_seconds,
                                        timed_out='INTERRUPT Error: Interrupted' in error or 'TimeoutError:' in error)
                        row['error'] = measured['error']
                    row['warmups' if repetition < 0 else 'end_to_end'].append(measured)
                    save(path, record)
                full_tables = tuple(sorted(a[0] for a in query[0]))
                for sample in row['end_to_end']:
                    if sample['repetition'] in retained_repetitions:
                        continue
                    if sample['status'] == 'ok':
                        values = {tuple(v['tables']): v['estimate'] for v in sample['injected_estimates']}
                        if full_tables in values:
                            sample['full_query_qerror'] = qerror(values[full_tables], row['truth'])
                save(path, record)
                print(job['id'], index, [x['status'] for x in row['end_to_end']], flush=True)
            record['metrics'] = model.metrics
            record['status'] = 'complete' if not any(r['error'] or r['ce_error'] for r in record['rows']) else 'complete_with_query_failures'
    except Exception:
        record.update(status='failed', error=traceback.format_exc())
        traceback.print_exc()
    finally:
        for connection in list(native._connections.values()):
            connection.close()
        native._connections.clear()
        native.connection = initial_connection
        if db is not None:
            db.close()
        save(path, record)
    return 0 if record['status'] != 'failed' else 1


def compact(model, directory, domains):
    """Same compact deployed native representation as the clean-paper package."""
    import ctypes
    import subprocess
    import native_api as native
    roles = directory / 'roles.txt'
    roles.write_text(str(len(domains)) + '\n' + ''.join(
        json.dumps(d) + ' ' + str(len(bindings)) + '\n' + ''.join(
            json.dumps(t) + ' ' + json.dumps(c) + '\n' for t, c in bindings)
        for d, bindings in domains.items()))
    output = directory / 'compact.bin'
    build = Path(os.environ['CARDEST_BUILD_DIR'])
    result = subprocess.run([str(build / 'cardest_compact'), str(directory / 'synopsis.bin'),
                             str(roles), str(output)], check=True, capture_output=True, text=True)
    detail = json.loads(result.stdout)
    save(directory / 'compaction.json', detail)
    model.close()
    model.handle = ctypes.c_void_p()
    native.call('ce_session_open', str(output).encode(), ctypes.byref(model.handle))
    model.metrics['uncompacted_serialized_state_bytes'] = model.metrics['serialized_state_bytes']
    model.metrics['serialized_state_bytes'] = detail['after_bytes']
    model.metrics['compaction_seconds'] = detail['compaction_seconds']
    model.metrics['preprocessing_seconds'] += detail['compaction_seconds']
    model.metrics['inference_state_path'] = str(output)


def load_skew(manifest):
    import numpy as np
    import pandas as pd
    from importlib.util import spec_from_file_location, module_from_spec
    spec = spec_from_file_location('frozen_skew_data', ROOT / 'skew2_study/data.py')
    data = module_from_spec(spec)
    spec.loader.exec_module(data)
    package = ROOT / 'datasets/SKEW-2'
    case = next(c for c in json.loads((package / 'manifest.json').read_text())['cases']
                if c['id'] == manifest['datasets']['skew']['case'])
    tables = {}
    for table, metadata in case['tables'].items():
        frame = pd.read_csv(package / metadata['path'], dtype=np.int64)
        import hashlib
        if hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest() != metadata['array_sha256']:
            raise ValueError('SKEW table array mismatch')
        tables[table] = frame
    return tables, {'key': [(t, 'k') for t in tables]}, case['rows'], [data.ir(q) for q in data.queries()]


def direct_model(job, tables, domains, queries, directory, config, stack, record, manifest):
    method = job['method']
    if job['dataset'] == 'skew':
        return skew_model(method, tables, domains, queries, directory, config, stack, record)
    if method == 'factorjoin' and job['dataset'] == 'financial':
        from native_duckdb.factorjoin_optimized import install_training_compatibility
        _, exceptions = install_training_compatibility()
        from original_transfer import FactorJoin
        import Join_scheme.binning as binning
        from factorjoin_compat import equal_frequency_tuple_interface
        os.environ['ORIGINAL_FACTORJOIN_BUCKET'] = 'greedy'
        os.environ['ORIGINAL_FACTORJOIN_BINS'] = '200'
        interfaces = []
        with equal_frequency_tuple_interface(binning, interfaces):
            model = FactorJoin(tables, domains, {}, directory, config)
        model.metrics.update(gbsa_degenerate_groups=exceptions,
            gbsa_interface_adaptations=interfaces,
            server_configuration_change='Financial greedy200 replaces historical naive200; original 2D inference retained, no progressive reuse')
        save(directory / 'greedy_training_compatibility.json', dict(
            uniform_budget_transport='Uniform per-key-group budget dictionaries passed as the upstream scalar',
            degenerate_groups=exceptions, interface_adaptations=interfaces))
        return model
    if method in ('conditional', 'serial_voptimal'):
        from adapters.local import Ours
        return Ours(tables, domains, {}, directory, config)
    if method in ('postgres', 'postgres19'):
        from adapters.postgres import Estimator
        model = Estimator(tables, domains, {}, directory, config)
        expected = 'PostgreSQL 19.0' if method == 'postgres19' else 'PostgreSQL 16.15'
        if expected not in model.metrics['postgres_version']:
            model.close()
            raise ValueError('Standalone estimator requires ' + expected)
        return model
    if method == 'tkhist':
        from adapters.tkhist import Estimator
        return Estimator(tables, domains, queries, grid=200, topk=10, dataset=job['dataset'])
    if method == 'price':
        from synthetic_constructors import price_model
        return price_model(job, tables, domains, directory, config, stack)
    if method == 'wanderjoin':
        from xdb_common import XDB
        from xdb_server import server
        dsn = stack.enter_context(server(directory))
        return XDB(tables, domains, {}, directory, config, dsn=dsn, budget_ms=100, initial_samples=100)
    if method == 'deepdb' and job['dataset'] == 'financial':
        from deepdb_rdc_transfer import ComponentRDC
        return ComponentRDC(tables, domains, {}, directory, config)
    if method == 'factorjoin_stats100':
        from run_factorjoin_paper_pipeline import prepare_stats
        from factorjoin_stats import OriginalFactorJoin
        from factorjoin_progressive import Progressive
        artifact = prepare_stats(directory)
        return Progressive(OriginalFactorJoin(tables, domains, {}, directory, config, artifact,
            model_name='model_stats_greedy_100.pkl', implementation='Original greedy100 2D BN; query-local progressive reuse'))
    if method == 'factorjoin_job_sampling':
        from adapters.postgres import Estimator
        from factorjoin_job_sampling import JobSampling
        base = directory / 'source_postgres'
        base.mkdir()
        pg = Estimator(tables, domains, {}, base, config)
        stack.callback(pg.close)
        if 'PostgreSQL 16.15' not in pg.metrics['postgres_version']:
            raise ValueError('JOB sampling transport requires PostgreSQL 16.15')
        reference = base / 'result.json'
        save(reference, dict(metrics=pg.metrics))
        return JobSampling(tables, domains, directory, bins=100,
            dsn=os.environ['CARDEST_POSTGRES_PG_DSN'], pg_reference=reference)
    raise ValueError(('No direct constructor', job['dataset'], method))


def skew_model(method, tables, domains, queries, directory, config, stack, record):
    if method in ('conditional', 'serial_voptimal'):
        from adapters.local import Ours
        return Ours(tables, domains, {}, directory, config)
    if method in ('postgres', 'postgres19', 'tkhist'):
        return direct_model(dict(dataset='financial', method=method), tables, domains,
                            queries, directory, config, stack, record, {})
    if method == 'duckdb':
        from adapters.local import DuckDB
        return DuckDB(tables, domains, {}, directory, config)
    if method == 'deepdb':
        from skew_rdc import SkewRDC
        return SkewRDC(tables, domains, queries, directory, config)
    # Reuse the existing SKEW schema transport and faithful upstream constructors.
    baselines, module = skew_helpers()
    if method in ('factorjoin', 'bayescard', 'deepdb_relationship'):
        os.environ['ORIGINAL_FACTORJOIN_BUCKET'] = 'greedy'
        os.environ['ORIGINAL_FACTORJOIN_BINS'] = '200'
        return baselines.construct('deepdb' if method == 'deepdb_relationship' else method,
                                   tables, domains, queries, directory, 17, stack, record)
    if method == 'lpbound':
        from lpbound_transfer import WorkerEstimator
        return WorkerEstimator(tables, domains, {}, directory, dict(config, numeric_encoding='rank'))
    if method in ('price', 'wanderjoin'):
        # This helper only constructs models; it does not invoke its old coordinator.
        return module.construct(method, tables, domains, queries, directory,
                                dict(seed=17), stack, record)
    raise ValueError(method)


def skew_helpers():
    """Load legacy generic module names without colliding with common's run.py."""
    from importlib.util import spec_from_file_location, module_from_spec
    def load(name, path):
        spec = spec_from_file_location(name, path)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    old_run, old_data = sys.modules.get('run'), sys.modules.get('data')
    sys.path[:0] = [str(ROOT / 'synthetic_filter_shift'), str(ROOT / 'skew2_study')]
    try:
        sys.modules['run'] = load('synthetic_run_helper', ROOT / 'synthetic_filter_shift/run.py')
        sys.modules['data'] = load('skew_data_helper', ROOT / 'skew2_study/data.py')
        import baselines
        module = load('skew_constructors', ROOT / 'skew2_study/experiment.py')
        return baselines, module
    finally:
        for name, previous in [('run', old_run), ('data', old_data)]:
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
