"""Standalone PostgreSQL native CE; no PRICE features, model, or answer cache.

Each fresh run loads its own schema. ANALYZE is the measured statistics build;
input loading and diagnostic catalog export are reported separately. Physical
statistics storage cannot be isolated from shared PostgreSQL catalogs.
"""
import hashlib
import json
import os
import tempfile
import time

import numpy as np
import psycopg2
from psycopg2 import sql as pgsql

from common import OPS, quote, sql


def postgres_sql(query):
    """Equivalent typed literals avoid casting BIGINT columns to NUMERIC.

    The common serializer emits 2.0 even for integer predicates. PostgreSQL then
    loses column statistics on (bigint_column)::numeric. Integer-valued constants
    are emitted without a decimal; fractional constants keep their original value.
    """
    atoms, _, _ = query
    seen, sources, conditions = {}, [], []
    for i, (table, columns, axes, predicates) in enumerate(atoms):
        alias = 'a' + str(i)
        sources.append(quote(table) + ' AS ' + alias)
        for column, variable in zip(columns, axes):
            reference = alias + '.' + quote(column)
            if variable in seen:
                conditions.append(reference + '=' + seen[variable])
            else:
                seen[variable] = reference
        for column, operator, value in predicates:
            value = float(value)
            if not np.isfinite(value):
                raise ValueError('Nonfinite predicate literal')
            literal = str(int(value)) if value.is_integer() else repr(value)
            conditions.append(alias + '.' + quote(column) + ' ' + OPS[operator] + ' ' + literal)
    return 'SELECT COUNT(*) FROM ' + ', '.join(sources) + ' WHERE ' + (' AND '.join(conditions) or 'TRUE')


def cardinality_plan(plan):
    """COUNT(*) emits one row; CE is the cardinality of its input relation."""
    if plan['Node Type'] != 'Aggregate' or len(plan.get('Plans', [])) != 1:
        raise ValueError('Expected nonparallel COUNT aggregate with one child')
    return plan['Plans'][0]


class Estimator:
    def __init__(self, tables, domains, training, directory, config):
        self.directory = directory
        self.pg = psycopg2.connect(os.environ.get(
            'CARDEST_POSTGRES_PG_DSN', 'dbname=postgres host=/tmp port=55432'))
        self.pg.autocommit = True
        self.trace = {}
        digest = hashlib.sha256(str(directory.resolve()).encode()).hexdigest()[:16]
        self.schema = 'standalone_ce_' + digest
        tick = time.perf_counter()
        with self.pg.cursor() as cur:
            cur.execute(pgsql.SQL('CREATE SCHEMA {}').format(pgsql.Identifier(self.schema)))
            cur.execute(pgsql.SQL('SET search_path TO {}, pg_catalog').format(pgsql.Identifier(self.schema)))
            for statement in (
                'SET max_parallel_workers_per_gather=0',
                'SET default_statistics_target=100',
                "SET statement_timeout='60s'",
                'SET jit=off',
            ):
                cur.execute(statement)
            cur.execute('SELECT version()')
            version = cur.fetchone()[0]
            column_types = {}
            for table, frame in tables.items():
                column_types[table] = {}
                definitions = []
                for column in frame:
                    values = frame[column].to_numpy()
                    valid = values[np.isfinite(values)]
                    integer = np.all(valid == np.trunc(valid))
                    kind = 'BIGINT' if integer else 'DOUBLE PRECISION'
                    column_types[table][column] = kind
                    definitions.append(pgsql.SQL('{} ' + kind).format(pgsql.Identifier(column)))
                cur.execute(pgsql.SQL('CREATE TABLE {} ({}) WITH (autovacuum_enabled=false)').format(
                    pgsql.Identifier(table), pgsql.SQL(', ').join(definitions)))
                # Match the common/native inferred integer/float type contract.
                # Decimal-free integer CSV also preserves BIGINT values > 2^53.
                typed = frame.copy()
                for column, kind in column_types[table].items():
                    if kind == 'BIGINT':
                        typed[column] = typed[column].astype('Int64')
                with tempfile.TemporaryFile(mode='w+', encoding='utf-8') as buffer:
                    typed.to_csv(buffer, index=False, header=False, na_rep='\\N')
                    buffer.seek(0)
                    command = pgsql.SQL("COPY {} FROM STDIN WITH (FORMAT CSV, NULL '\\N')").format(pgsql.Identifier(table))
                    cur.copy_expert(command.as_string(self.pg), buffer)
        loading = time.perf_counter() - tick
        tick = time.perf_counter()
        with self.pg.cursor() as cur:
            for table in tables:
                cur.execute(pgsql.SQL('ANALYZE {}').format(pgsql.Identifier(table)))
        analyze = time.perf_counter() - tick
        with self.pg.cursor() as cur:
            cur.execute('SELECT name, setting, unit FROM pg_settings ORDER BY name')
            settings = {name: dict(setting=value, unit=unit) for name, value, unit in cur.fetchall()}
            cur.execute('SELECT row_to_json(s) FROM pg_stats s WHERE schemaname=%s ORDER BY tablename, attname', (self.schema,))
            stats = [r[0] for r in cur.fetchall()]
            self.initial_statistics = stats
            self.initial_relations = self.relations(cur)
            counts = {}
            for table, frame in tables.items():
                cur.execute(pgsql.SQL('SELECT COUNT(*) FROM {}').format(pgsql.Identifier(table)))
                counts[table] = cur.fetchone()[0]
                if counts[table] != len(frame):
                    raise AssertionError(('PostgreSQL COPY row count', table))
        snapshot = directory / 'postgres_statistics.json'
        snapshot.write_text(json.dumps(dict(schema=self.schema, version=version,
            column_types=column_types, source_rows=counts, settings=settings, pg_stats=stats,
            relations=self.initial_relations), indent=2) + '\n')
        self.metrics = dict(preprocessing_seconds=analyze,
            database_loading_seconds=loading, analyze_seconds=analyze,
            serialized_state_bytes=None,
            state_size_kind='Unavailable: native statistics live in shared system catalogs; JSON export is diagnostic only',
            diagnostic_statistics_export_bytes=snapshot.stat().st_size,
            statistics_path=str(snapshot), statistics_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest(),
            postgres_version=version, schema=self.schema,
            config='Native PostgreSQL CE; default_statistics_target=100, no extended statistics, no indexes/constraints, parallel query disabled',
            source_rows_verified=counts,
            automatic_maintenance='Disabled on benchmark tables before COPY; explicit ANALYZE only',
            timing_scope='Per-table ANALYZE, excluding database ingestion, catalog export and row-count validation')

    def relations(self, cur):
        cur.execute('SELECT c.relname, c.reltuples, c.relpages, c.reloptions '
            'FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace '
            "WHERE n.nspname=%s AND c.relkind='r' ORDER BY c.relname", (self.schema,))
        return [dict(table=t, reltuples=tuples, relpages=pages, options=options) for t, tuples, pages, options in cur.fetchall()]

    def estimate(self, query):
        canonical = sql(query)
        statement = postgres_sql(query)
        with self.pg.cursor() as cur:
            cur.execute('EXPLAIN (FORMAT JSON) ' + statement)
            document = cur.fetchone()[0][0]
        plan = cardinality_plan(document['Plan'])
        value = float(plan['Plan Rows'])
        # Evidence capture only: never read a saved prediction to answer a call.
        self.trace[canonical] = dict(estimate=value, explained_sql=statement, explain=document)
        return value

    def close(self):
        (self.directory / 'postgres_plans.json').write_text(json.dumps(self.trace, indent=2) + '\n')
        try:
            with self.pg.cursor() as cur:
                cur.execute('SELECT row_to_json(s) FROM pg_stats s WHERE schemaname=%s ORDER BY tablename, attname', (self.schema,))
                final_statistics = [r[0] for r in cur.fetchall()]
                final_relations = self.relations(cur)
            final = self.directory / 'postgres_statistics_end.json'
            final.write_text(json.dumps(dict(pg_stats=final_statistics, relations=final_relations), indent=2) + '\n')
            self.metrics.update(end_statistics_path=str(final),
                end_statistics_sha256=hashlib.sha256(final.read_bytes()).hexdigest(),
                statistics_stable_across_campaign=(final_statistics == self.initial_statistics and final_relations == self.initial_relations))
            if not self.metrics['statistics_stable_across_campaign']:
                raise AssertionError('PostgreSQL statistics changed during the campaign')
        finally:
            self.pg.close()
