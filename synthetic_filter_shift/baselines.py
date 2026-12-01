"""Isolated fresh baseline jobs on the frozen filter-shift workload.

Run the coordinator through reproduction/benchmark_exclusive.py. No benchmark
tables/manuscripts are updated. This is accuracy only, not matched resources.
"""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import signal
import subprocess
import sys
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BENCH = ROOT / 'full_scale_benchmark'
REP = BENCH / 'reproduction'
sys.path[:0] = [str(HERE), str(BENCH), str(REP)]
# Original LpBound runs in its separate modern environment. The other workers
# need the same legacy dependencies as the existing common benchmark.
if '--method' not in sys.argv or sys.argv[sys.argv.index('--method') + 1] != 'lpbound':
    sys.path.insert(0, str(BENCH / 'deps_legacy'))
from run import generate, workload
from common import qerror, sql
import numpy as np
import pandas as pd

METHODS = ['duckdb', 'factorjoin', 'bayescard', 'deepdb', 'tkhist',
           'lpbound', 'sumrdf', 'price', 'wanderjoin']


def save(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@contextmanager
def price_server(directory):
    from repro_paths import resolve, settings, configure
    configure()
    pg = resolve(settings()['tools']['pg_bin'])
    cluster = directory / 'pgdata'
    log = directory / 'postgres-server.log'
    with (directory / 'postgres-control.log').open('w') as stream:
        subprocess.run([str(pg / 'initdb'), '-D', str(cluster), '-A', 'trust', '--no-locale'],
                       stdout=stream, stderr=stream, check=True)
        # Each worker owns its fresh cluster; existing benchmark DBs are untouched.
        subprocess.run([str(pg / 'pg_ctl'), '-D', str(cluster), '-o',
                        '-k /tmp -p 55439 -h 127.0.0.1 -c shared_buffers=64MB -c max_parallel_workers_per_gather=0',
                        '-l', str(log), 'start'], stdout=stream, stderr=stream, check=True)
        try:
            yield 'dbname=postgres host=/tmp port=55439'
        finally:
            subprocess.run([str(pg / 'pg_ctl'), '-D', str(cluster), '-m', 'fast', 'stop'],
                           stdout=stream, stderr=stream, check=True)


def construct(method, tables, domains, queries, directory, seed, stack, record):
    config = dict(seed=seed, training_rows=1000000, walks=1000)
    if method in ('factorjoin', 'bayescard', 'deepdb'):
        # A total, unique key dictionary is a lossless PK bridge for the original
        # schema adapters. No artificial uniqueness is asserted on source tables.
        keys = np.unique(np.concatenate([df.k.to_numpy() for df in tables.values()]))
        extended = dict(tables, keydict=pd.DataFrame({'k': keys}))
        extended_domains = {'key': [('keydict', 'k'), *domains['key']]}
        assert extended['keydict'].k.is_unique
        assert all(df.k.isin(keys).all() for df in tables.values())
        record['schema_transport'] = dict(kind='lossless unique key dictionary bridge',
            additional_rows=len(keys), equivalence='Every key has exactly one dictionary match; joining the bridge preserves multiplicity.',
            extended_sql='Original adapter adds the dictionary equality bridge; target SQL/truth remain unchanged.')
        if method == 'factorjoin':
            sys.path.insert(0, str(REP / 'deps_factorjoin'))
        from original_transfer import FactorJoin, BayesCard, DeepDB
        cls = dict(factorjoin=FactorJoin, bayescard=BayesCard, deepdb=DeepDB)[method]
        return cls(extended, extended_domains, {}, directory, config)
    if method == 'duckdb':
        import duckdb
        from adapters.local import DuckDB
        db = stack.enter_context(duckdb.connect())
        db.execute('SET threads=1')
        for table, frame in tables.items():
            db.register('input_frame', frame)
            db.execute(f'CREATE TABLE "{table}" AS SELECT * FROM input_frame')
            db.unregister('input_frame')
        record['duckdb_version'] = duckdb.__version__
        return DuckDB(tables, domains, {}, directory, dict(config, db=db))
    if method == 'tkhist':
        from adapters.tkhist import Estimator
        model = Estimator(tables, domains, queries, grid=200, topk=10)
        record['construction_warnings'] = model.failures
        state = directory / 'inference_state.pkl'
        state.write_bytes(pickle.dumps(model.models, pickle.HIGHEST_PROTOCOL))
        model.metrics.update(serialized_state_bytes=state.stat().st_size,
            implementation='Pinned original TKHist histogram operators with existing supplied-schema transport',
            config='200 grid edges, topk10, original last-row-per-key corrector; 4000 dominant items')
        return model
    if method == 'lpbound':
        import lpbound_transfer
        # This workload has no FK-PK relationships. An empty declaration is the
        # truthful metadata; no unique role is invented and no LP code changes.
        lpbound_transfer.relationships = lambda tables, domains: []
        model = lpbound_transfer.Estimator(tables, domains, {}, directory, dict(config, numeric_encoding='rank'))
        record['schema_transport'] = 'No FK-PK declarations; existing lossless rank encoding for numeric literals'
        return model
    if method == 'sumrdf':
        from adapters.sumrdf import Estimator
        return Estimator(tables, domains, {}, directory, config)
    if method == 'price':
        from adapters.price_original_shared import Estimator
        dsn = stack.enter_context(price_server(directory))
        os.environ['PRICE_SHARED_DATASET'] = 'synthetic'
        os.environ['PRICE_SHARED_PG_DSN'] = dsn
        # Schema-only type declarations: k is a continuous join attribute;
        # cohort gets both its numeric histogram and original discrete summary.
        aliases = {t: t for t in tables}
        metadata = dict(abbrev=aliases, col_type={t:dict(ctn=['k','cohort'], dsct=['cohort'], PK=[]) for t in tables})
        path = directory / 'abbrev_col_type.pkl'
        path.write_bytes(pickle.dumps(metadata, protocol=4))
        return Estimator(tables, domains, {}, directory, dict(config, column_metadata=str(path)))
    if method == 'wanderjoin':
        from xdb_server import server
        from xdb_common import XDB
        dsn = stack.enter_context(server(directory))
        return XDB(tables, domains, {}, directory, config, dsn=dsn, budget_ms=100, initial_samples=100)
    raise ValueError(method)


def worker(args):
    reference = json.loads(Path(args.reference).read_text())
    case = reference['runs'][args.case]
    directory = Path(args.directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    path = directory / 'result.json'
    record = dict(method=args.method, seed=case['seed'], strength=case['strength'],
        status='building', rows=[], reference_sha256=digest(args.reference),
        driver_sha256=digest(__file__), query_count=len(case['rows']),
        repeats=(3 if args.method == 'wanderjoin' else 1),
        comparison_scope='Fresh accuracy, existing default baseline settings; no matched-resource or latency claims')
    save(path, record)
    np.random.seed(case['seed'])
    import random
    random.seed(case['seed'])
    tables = generate(case['seed'], case['strength'], reference['configuration']['keys'])
    for t, df in tables.items():
        assert hashlib.sha256(df.to_numpy(dtype='<i8').tobytes()).hexdigest() == case['table_sha256'][t]
    domains = {'key': [(t, 'k') for t in tables]}
    queries = [q for _, q in workload()]
    for query, old in zip(queries, case['rows']):
        assert sql(query) == old['sql']
    record['input_hash_parity'] = True
    with ExitStack() as stack:
        estimator = None
        try:
            estimator = construct(args.method, tables, domains, queries, directory, case['seed'], stack, record)
            if hasattr(estimator, 'close'):
                stack.callback(estimator.close)
            record.update(status='running', metrics=estimator.metrics)
            save(path, record)
            for query, old in zip(queries, case['rows']):
                row = dict(query=old['query'], sql=old['sql'], family=old['family'], truth=old['truth'],
                           estimate=None, error=None)
                try:
                    values = [float(estimator.estimate(query)) for _ in range(record['repeats'])]
                    if any(not math.isfinite(v) or v < 0 for v in values):
                        raise ValueError(('Invalid estimates', values))
                    value = float(np.median(values))
                    row.update(estimate=value, estimates=values, qerror=qerror(value, old['truth']))
                    if hasattr(estimator, 'statement'):
                        row['transport_sql'] = estimator.statement(query)
                except NotImplementedError:
                    row.update(status='unsupported', error=traceback.format_exc())
                except Exception:
                    row.update(status='failed', error=traceback.format_exc())
                record['rows'].append(row)
                save(path, record)
            record['status'] = 'complete' if all(r['estimate'] is not None for r in record['rows']) else 'partial'
        except NotImplementedError:
            record.update(status='unsupported', error=traceback.format_exc())
        except Exception:
            record.update(status='setup_failed', error=traceback.format_exc())
        finally:
            save(path, record)
    from upstream_cleanup import close_training_pools
    close_training_pools()
    print(args.method, case['seed'], case['strength'], record['status'], flush=True)
    return record['status']


def report(output, reference):
    import csv
    cases = reference['runs']
    records = []
    for path in sorted(output.glob('case*/*/attempt*/result.json')):
        record = json.loads(path.read_text())
        record['path'] = str(path)
        records.append(record)
    # Explicitly use latest attempts; earlier failures remain on disk.
    selected = {}
    for record in records:
        selected[record['seed'], record['strength'], record['method']] = record
    summary = []
    for strength in reference['configuration']['strengths']:
        for family in ('aligned', 'disjoint', 'range', 'all'):
            for method in METHODS:
                pairs = []
                errors = []
                total = 0
                for case in cases:
                    if case['strength'] != strength:
                        continue
                    record = selected.get((case['seed'], strength, method), {})
                    rows = {r['query']:r for r in record.get('rows', [])}
                    for old in case['rows']:
                        if family != 'all' and old['family'] != family:
                            continue
                        total += 1
                        row = rows.get(old['query'])
                        if row and row.get('estimate') is not None:
                            assert row['truth'] == old['truth'] and row['sql'] == old['sql']
                            pairs.append((row, old))
                        else:
                            errors.append((row or record).get('error', 'Missing query/result'))
                item = dict(strength=strength, family=family, method=method, total=total,
                            succeeded=len(pairs), failed_or_unsupported=total-len(pairs),
                            zero_truths=sum(old['truth']==0 for _,old in pairs))
                for name, values in [('baseline', [r['qerror'] for r,_ in pairs]),
                                     ('ours_block', [r['qerrors']['spectral_block'] for _,r in pairs]),
                                     ('ours_cc', [r['qerrors']['spectral_cc'] for _,r in pairs])]:
                    item[name+'_median'] = float(np.median(values)) if values else None
                    item[name+'_p95'] = float(np.quantile(values,.95)) if values else None
                item['cc_better'] = sum(old['qerrors']['spectral_cc'] < row['qerror']-1e-9 for row,old in pairs)
                item['cc_worse'] = sum(old['qerrors']['spectral_cc'] > row['qerror']+1e-9 for row,old in pairs)
                item['baseline_exact_zero'] = sum(row['truth']==0 and row['estimate']==0 for row,_ in pairs)
                summary.append(item)
    save(output / 'comparison.json', dict(rows=summary, records=[dict(method=r['method'],seed=r['seed'],
        strength=r['strength'],status=r['status'],path=r['path'],error=r.get('error')) for r in selected.values()],
        unavailable=dict(flat='Public FSPN artifact lacks relational FLAT ensemble/SQL pipeline'),
        reference_sha256=digest(args.reference)))
    with (output / 'comparison.csv').open('w') as stream:
        writer=csv.DictWriter(stream, fieldnames=list(summary[0]));writer.writeheader();writer.writerows(summary)
    lines = ['# Fresh synthetic baseline accuracy comparison', '',
        'All methods use the same frozen 576 target SQL/truth pairs and regenerated data hashes. '
        'Baseline defaults are not resource matched. Existing native Block/CC results are frozen references. '
        'Learned methods use a lossless unique-key dictionary bridge. Wander Join is original XDB '
        '(100 ms, 100 initial samples), with the median of three fresh calls. '
        'Original LpBound uses 5000 MCVs, 128 buckets, pmax10 and no FK-PK declarations. '
        'SumRDF supports equality only. PRICE uses unchanged original statistics/features and its published checkpoint. '
        'No timing or end-to-end execution claims. Missing queries are never imputed. '
        'Ours is recomputed on each baseline successful subset. Zero truth uses max(count,1) q-error.', '',
        '## Strong dependence (0.95), all filter families', '',
        '| Method | Coverage | Median q-error | p95 | Paired ours Block median | Paired ours CC median |',
        '|---|---:|---:|---:|---:|---:|']
    fmt=lambda x:'—' if x is None else f'{x:.3g}'
    for row in summary:
        if row['strength']==.95 and row['family']=='all':
            lines.append(f'| {row["method"]} | {row["succeeded"]}/{row["total"]} | {fmt(row["baseline_median"])} | {fmt(row["baseline_p95"])} | {fmt(row["ours_block_median"])} | {fmt(row["ours_cc_median"])} |')
    lines += ['', '## Coverage by method', '', '| Method | Successful queries | Setup statuses |', '|---|---:|---|']
    for method in METHODS:
        recs=[r for r in selected.values() if r['method']==method]
        n=sum(sum(row.get('estimate') is not None for row in r['rows']) for r in recs)
        status={s:sum(r['status']==s for r in recs) for s in sorted({r['status'] for r in recs})}
        lines.append(f'| {method} | {n}/576 | {status} |')
    lines += ['| flat | 0/576 | Unavailable public relational artifact |', '',
              'Full strength/family breakdown and paired wins/losses are in comparison.csv/json. '
              'All failed attempts and tracebacks remain under case*/method/attempt*.']
    (output/'report.md').write_text('\n'.join(lines)+'\n')


def coordinate(args):
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    reference=json.loads(Path(args.reference).read_text())
    jobs=[]
    for i,case in enumerate(reference['runs']):
        if args.cases is not None and i not in args.cases:
            continue
        for method in args.methods:
            directory=output/f'case{i:02d}_seed{case["seed"]}_dependence{case["strength"]:g}'/method
            previous=sorted(directory.glob('attempt*/result.json'))
            if previous:
                old=json.loads(previous[-1].read_text())
                if old['status'] in ('complete','partial','unsupported') and not args.retry_failed:
                    continue
                if old['status']=='complete':
                    continue
            attempt=directory/f'attempt{len(list(directory.glob("attempt*")))+1:02d}'
            python=str(ROOT/'full_scale_benchmark/reproduction/lp-env/bin/python') if method=='lpbound' else sys.executable
            command=[python,str(Path(__file__)), '--method',method,'--case',str(i),
                     '--directory',str(attempt),'--reference',str(Path(args.reference).resolve())]
            directory.mkdir(parents=True,exist_ok=True)
            log=directory/(attempt.name+'.log')
            job=dict(case=i,method=method,command=command,status='running',log=str(log))
            jobs.append(job);save(output/'jobs.json',dict(status='running',jobs=jobs))
            print('RUN',i,method,flush=True)
            with log.open('w') as stream:
                child=subprocess.Popen(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,
                    start_new_session=True,env=dict(os.environ,PYTHONHASHSEED='0'))
                try:
                    code=child.wait(timeout=args.job_timeout)
                    job.update(status='finished',exit_code=code)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid,signal.SIGKILL);child.wait();job.update(status='timeout')
            if not (attempt/'result.json').exists():
                attempt.mkdir(exist_ok=True)
                save(attempt/'result.json',dict(method=method,seed=case['seed'],strength=case['strength'],
                    status='worker_failed',rows=[],error=log.read_text()[-12000:]))
            elif job['status']=='timeout':
                result=json.loads((attempt/'result.json').read_text());result['status']='timeout';save(attempt/'result.json',result)
            report(output,reference)
    save(output/'jobs.json',dict(status='complete',jobs=jobs))
    report(output,reference)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',default=str(HERE/'results_20261124/results.json'))
    parser.add_argument('--output',default=str(HERE/'baselines_20261124'))
    parser.add_argument('--methods',nargs='+',choices=METHODS,default=METHODS)
    parser.add_argument('--cases',nargs='+',type=int)
    parser.add_argument('--job-timeout',type=int,default=600)
    parser.add_argument('--retry-failed',action='store_true')
    parser.add_argument('--method',choices=METHODS)
    parser.add_argument('--case',type=int)
    parser.add_argument('--directory')
    args=parser.parse_args()
    if args.method:
        status=worker(args)
        sys.stdout.flush();sys.stderr.flush()
        # Some original libraries spin in interpreter teardown after all data is
        # saved and training pools are closed. The common workers do the same.
        os._exit(0 if status in ('complete','partial','unsupported') else 1)
    else:
        coordinate(args)
