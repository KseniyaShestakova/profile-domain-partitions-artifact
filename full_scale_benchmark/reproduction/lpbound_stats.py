"""Run original LpBound STATS statistics and accuracy pipeline on STATS-CEB.

The Python frontend is timed end-to-end and exports fresh LPs. Native solver-only
timing is a separate metric; precomputed-query inputs are not a DB synopsis.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'full_scale_benchmark/vendor/LpBound'


def canonical(sql):
    sql = sql.lower().replace('::timestamp', '').replace('select count(*)', 'select *')
    return re.sub(r'\s+', '', sql).rstrip(';')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--limit', type=int, default=0)
    args = p.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sys.path[:0] = [str(SOURCE / 'src'), str(SOURCE)]
    from lpbound.config.paths import LpBoundPaths
    from lpbound.config.lpbound_config import LpBoundConfig
    from lpbound.acyclic.lpbound import build_lpbound_statistics, estimate
    import duckdb
    import numpy as np
    original_connect=duckdb.connect
    def single_thread_connect(*a,**kw):
        connection=original_connect(*a,**kw)
        connection.execute('SET threads=1')
        connection.execute("SET memory_limit='8GB'")
        return connection
    duckdb.connect=single_thread_connect
    LpBoundPaths.DATA_DIR = out / 'data'
    LpBoundPaths.DATA_DIR.mkdir()
    LpBoundPaths.OUTPUT_DIR = out / 'generated'
    LpBoundPaths.GENERATED_SQL_DIR = out / 'generated/sql'
    LpBoundPaths.GENERATED_SQL_DIR.mkdir(parents=True)
    shutil.copytree(SOURCE / 'data/sql_scripts', out / 'data/sql_scripts')
    from lpbound_csv_paths import stage_csv_directory
    csv_transport = stage_csv_directory(SOURCE / 'data/datasets/stats', out / 'data/datasets/stats')
    (out/'csv_transport.json').write_text(json.dumps(csv_transport,indent=2)+'\n')
    (out / 'lps').mkdir()
    workload = SOURCE / 'benchmarks/workloads/stats/statsQueries.sql'
    queries = workload.read_text().splitlines()
    truth = json.loads((ROOT / 'real_ce_benchmark/results.json').read_text())['rows']
    if len(queries) != len(truth) or any(canonical(q) != canonical(t['sql']) for q, t in zip(queries, truth)):
        raise ValueError('LpBound workload is not the verified 146-query STATS-CEB in the same order')
    config = LpBoundConfig(benchmark_name='stats', num_mcvs=5000, num_buckets=128, p_max=10)
    result = {'method': 'LpBound', 'dataset': 'STATS-CEB', 'status': 'building',
        'source': json.loads((ROOT / 'full_scale_benchmark/sources.json').read_text())['LpBound'],
        'config': {'num_mcvs': 5000, 'num_buckets': 128, 'p_max': 10, 'duckdb_threads':1, 'memory_limit':'8GB'},
        'workload_sha256': hashlib.sha256(workload.read_bytes()).hexdigest(),
        'workload_verified': True, 'duckdb': duckdb.__version__, 'rows': [],
        'timing_scope': 'Original Python frontend including statistics lookup, LP construction and OR-Tools solution; NOT native C++ solver latency',
        'e2e_seconds': None}
    path = out / 'result.json'
    path.write_text(json.dumps(result, indent=2))
    try:
        start = time.perf_counter()
        result['preprocessing_stages'] = build_lpbound_statistics(config)
        result['preprocessing_seconds'] = time.perf_counter() - start
        result['retained_database_bytes_upper_bound'] = (out / 'data/duckdb/stats_duckdb.db').stat().st_size
        result['storage_scope'] = 'Whole original DuckDB artifact including source/build tables; not isolated synopsis bytes'
        result['status'] = 'estimating'
        path.write_text(json.dumps(result, indent=2))
        for i, query in enumerate(queries[:args.limit or len(queries)]):
            row = {'index': i, 'truth': truth[i]['truth'], 'sql': query}
            try:
                start = time.perf_counter()
                value = float(estimate(query, config, dump_lp_program_file=str(out / 'lps' / ('stats_full_estimations_' + str(i+1) + '.lp'))))
                row.update(estimate=value, online_seconds=time.perf_counter()-start)
                row['qerror'] = max(max(value, 1)/max(row['truth'], 1), max(row['truth'], 1)/max(value, 1))
            except Exception:
                row['error'] = traceback.format_exc()
            result['rows'].append(row)
            path.write_text(json.dumps(result, indent=2))
            print(i, row.get('estimate'), row.get('qerror'), flush=True)
        good = [r for r in result['rows'] if 'estimate' in r]
        result['summary'] = {'queries': len(result['rows']), 'succeeded': len(good),
            'qerror_quantiles': {str(p): float(np.quantile([r['qerror'] for r in good], p)) for p in [.5, .95, .99]} if good else {}}
        result['status'] = 'complete' if len(good) == len(result['rows']) else 'partial'
    except Exception:
        result['status'] = 'failed'
        result['error'] = traceback.format_exc()
        raise
    finally:
        path.write_text(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
