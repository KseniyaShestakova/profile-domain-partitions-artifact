"""Incremental original PRICE + shared DP/DuckDB benchmark. Run under the lock."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
import traceback

from repro_paths import ROOT, location, executable, settings, resolve, configure
configure()
from price_policy import TIMEOUT_SECONDS
HERE = ROOT / 'full_scale_benchmark'
sys.path.insert(0, str(HERE))
from common import full, qerror, sql, summary
import duckdb
import numpy as np
import psycopg2
import optimizer
from adapters.price_original_shared import Estimator


def save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def run(dataset, args):
    directory = args.output.resolve() / dataset / 'price'
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / 'result.json'
    result = dict(dataset=dataset, method='price', track='original_shared_duckdb', status='starting', rows=[], metrics={},
        configuration=dict(repeats=3, execution_repeats=3, query_timeout=300, seed=17),
        environment=dict(platform=platform.platform(), python=sys.version, duckdb=duckdb.__version__),
        timing_scope='SQL transport, PostgreSQL EXPLAIN, original SQL features, padding and CPU neural inference; no oracle or estimate cache.',
        end_to_end_scope='Shared connected left-deep DP optimizer and DuckDB with join_order/build_side_probe_side disabled. CE/planning plus execution; physical-plan verification outside timing, identical to CC.',
        censoring=dict(timeout_seconds=300, policy='Stop repetitions after first timed-out execution; count that query as 300 seconds in mean/median/quantiles and paired ratios, flag selected censored quantiles > 5min; do not retry.', quantiles='Empirical nearest rank for censored timing distributions.'))
    from repro_paths import configure, portable_path
    result['implementation_hashes'] = {portable_path(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in [Path(__file__), HERE / 'adapters/price_original_shared.py', HERE / 'optimizer.py', HERE / 'common.py', Path(__file__).with_name('repro_paths.py'), Path(__file__).with_name('price_policy.py'), configure()]}
    result['reproduction_config'] = portable_path(configure())
    save(path, result)
    tables, domains, queries, compiled, *_ = full.bench.study.load(dataset)
    result['total_query_count'] = min(args.limit, len(compiled)) if args.limit else len(compiled)
    result['workload_sha256'] = hashlib.sha256(json.dumps([(sql(q), queries[i]['truth']) for i, q in enumerate(compiled)], sort_keys=True).encode()).hexdigest()
    result['source_rows'] = {t: len(df) for t, df in tables.items()}
    result['source_columns'] = {t: list(df.columns) for t, df in tables.items()}
    db = duckdb.connect()
    db.execute('SET threads=1')
    db.execute("SET memory_limit='8GB'")
    for table, frame in tables.items():
        db.register('input_frame', frame)
        db.execute('CREATE TABLE "' + table + '" AS SELECT * FROM input_frame')
        db.unregister('input_frame')
    db.execute('ANALYZE')
    name = 'price_shared_' + hashlib.sha256(str(args.output.resolve()).encode()).hexdigest()[:16] + '_' + dataset.replace('.', '_')
    connection = psycopg2.connect(dbname='postgres', host=args.pg_host, port=args.pg_port)
    try:
        connection.autocommit = True
        with connection.cursor() as cur:
            cur.execute('CREATE DATABASE ' + name)
    finally:
        connection.close()
    os.environ['PRICE_SHARED_DATASET'] = dataset
    os.environ['PRICE_SHARED_PG_DSN'] = f'dbname={name} host={args.pg_host} port={args.pg_port}'
    estimator = None
    try:
        tick = time.perf_counter()
        estimator = Estimator(tables, domains, [], directory, dict(statistics_python=args.statistics_python, column_metadata=args.column_metadata))
        result['metrics'] = estimator.metrics
        result['metrics']['adapter_build_wall_seconds'] = time.perf_counter() - tick
        result['postgres_database'] = name
        result['stage'] = 'cardinality_estimation'
        save(path, result)
        for i, query in enumerate(compiled[:result['total_query_count']]):
            row = dict(index=i, truth=queries[i]['truth'], sql=sql(query), estimate=None, error=None,
                feature_sql=estimator.statement(query))
            try:
                estimator.estimate(query)
                times, values = [], []
                for _ in range(3):
                    tick = time.perf_counter()
                    values.append(float(estimator.estimate(query)))
                    times.append(time.perf_counter() - tick)
                row.update(estimate=values[-1], estimation_seconds=statistics.median(times),
                    estimation_timings=times, estimation_values=values, qerror=qerror(values[-1], row['truth']))
            except Exception:
                row['error'] = traceback.format_exc()
            result['rows'].append(row)
            result['summary'] = summary(result['rows'])
            save(path, result)
            print(dataset, 'CE', i, row.get('estimate'), row.get('error'), flush=True)
        result['stage'] = 'query_execution'
        save(path, result)
        for row in result['rows']:
            if row['estimate'] is None:
                continue
            row['end_to_end'] = []
            for repeat in range(3):
                tick = time.perf_counter()
                try:
                    execution = optimizer.execute(db, compiled[row['index']], estimator, row['truth'], 300)
                except duckdb.InterruptException:
                    execution = dict(status='timeout', censored=True, total_seconds=300., timeout_seconds=300,
                        observed_wall_seconds=time.perf_counter() - tick, note='Execution takes > 300 seconds; no retry.')
                except Exception:
                    execution = dict(status='failed', error=traceback.format_exc())
                row['end_to_end'].append(execution)
                save(path, result)
                print(dataset, 'E2E', row['index'], repeat, execution['status'], execution.get('total_seconds'), flush=True)
                if execution['status'] != 'ok':
                    break
        result['stage'] = 'finished'
        result['status'] = 'complete' if all(r['estimate'] is not None and all(e['status'] in ('ok', 'timeout') for e in r.get('end_to_end', [])) for r in result['rows']) else 'partial_failures'
        save(path, result)
    except Exception:
        result.update(status='failed', error=traceback.format_exc())
        save(path, result)
        raise
    finally:
        if estimator is not None:
            estimator.close()
        db.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--datasets', nargs='+', choices=['stats', 'imdb_full','imdb_1pct','financial','tpch_0.01','tpch_0.1','tpcds'], default=['stats', 'imdb_full'])
    p.add_argument('--column-metadata', help='Supplied abbrev_col_type.pkl for a new database; unchanged upstream generators consume it')
    p.add_argument('--limit', type=int, default=0)
    conf = settings()
    if conf['price']['timeout_seconds'] != TIMEOUT_SECONDS or conf['price']['retry_timeouts']:
        p.error('PRICE requires a 300-second timeout with no timeout retries')
    p.add_argument('--pg-bin', default=conf['tools']['pg_bin'])
    p.add_argument('--pg-data', default=conf['paths']['pg_data'])
    p.add_argument('--pg-host', default=conf['postgres']['host'])
    p.add_argument('--pg-port', type=int, default=conf['postgres']['shared_port'])
    p.add_argument('--statistics-python')
    p.add_argument('--query-timeout', type=int, choices=[TIMEOUT_SECONDS], default=TIMEOUT_SECONDS)
    args = p.parse_args()
    args.statistics_python = args.statistics_python or executable('statistics_python')
    if (resolve(args.pg_data) / 'postmaster.pid').exists():
        p.error('PostgreSQL cluster is already running; select a stopped isolated --pg-data cluster')
    pg = resolve(args.pg_bin)
    cluster = resolve(args.pg_data)
    args.output.mkdir(parents=True, exist_ok=True)
    # Existing stopped cluster; use a distinct port and fresh canonical databases.
    with (args.output / 'postgres.log').open('a') as log:
        subprocess.run([str(pg / 'pg_ctl'), '-D', str(cluster), '-o', f"-k {conf['postgres']['socket_dir']} -p {args.pg_port} -h {args.pg_host} -c shared_buffers=256MB -c work_mem=64MB -c max_parallel_workers_per_gather=0", '-l', str(args.output.resolve() / 'postgres-server.log'), 'start'], stdout=log, stderr=log, check=True)
        try:
            for dataset in args.datasets:
                run(dataset, args)
        finally:
            subprocess.run([str(pg / 'pg_ctl'), '-D', str(cluster), '-m', 'fast', 'stop'], stdout=log, stderr=log, check=True)


if __name__ == '__main__':
    main()
