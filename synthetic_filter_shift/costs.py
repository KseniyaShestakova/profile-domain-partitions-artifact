"""Matched-query timing/size follow-up. Run under the common benchmark lock.

Both SQL-to-estimate and its IR-to-estimate component are measured on each call.
Wander Join reports single-call observations and the actual three-call ensemble
cost, with separate 1/10/100-ms sampling budgets. Previous evidence is immutable.
"""
import argparse
from contextlib import ExitStack
import ctypes as C
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time
import traceback
import importlib.util

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(HERE))
import baselines as baseline
from run import generate,workload
from common import full,sql,qerror,query_text
from adapters.local import Ours
import native_api as native
from build_paths import native_library
import numpy as np
from sqlglot import exp
spec=importlib.util.spec_from_file_location('synthetic_sql_frontend',ROOT/'real_ce_benchmark/benchmark.py')
sql_frontend=importlib.util.module_from_spec(spec);spec.loader.exec_module(sql_frontend)

METHODS=['spectral_block','spectral_cc',*baseline.METHODS]
OPS={exp.EQ:np.equal,exp.NEQ:np.not_equal,exp.LT:np.less,exp.LTE:np.less_equal,
     exp.GT:np.greater,exp.GTE:np.greater_equal}


def compile_sql(statement):
    # Reuse the repository's SQL frontend, then perform the same numeric IR
    # conversion for every method. Schema metadata has one shared key domain.
    _,tables,keys,local,joins,groups=sql_frontend.parse(statement)
    assert len(groups)==1
    atoms=[]
    for alias,table in tables.items():
        columns=sorted(keys[alias]);axes=[]
        for column in columns:
            assert column=='k'
            axes.append(next(i for i,g in enumerate(groups) if (alias,column) in g))
        preds=[]
        for predicate in local[alias]:
            assert isinstance(predicate.this,exp.Column) and isinstance(predicate.expression,exp.Literal)
            preds.append((predicate.this.name,OPS[type(predicate)],float(predicate.expression.this)))
        atoms.append((table,columns,axes,preds))
    return atoms,['key'],[len(atoms)]


def open_native(case,method,reference_dir):
    directory=reference_dir/f'seed{case["seed"]}_dependence{case["strength"]:g}'/method
    metrics=json.loads((directory/'metrics.json').read_text())
    assert baseline.digest(native_library())==metrics['native_library_sha256']
    state=directory/('synopsis.txt' if method=='spectral_block' else 'synopsis.bin')
    files=[state]
    if method=='spectral_cc':files.append(Path(str(state)+'.counts'))
    model=Ours.__new__(Ours)
    model.lib=native.lib;model.handle=C.c_void_p();model.cache=C.c_size_t();model.metrics=dict(metrics)
    model.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
    model.lib.ce_session_open.restype=C.c_int
    model.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    model.lib.ce_session_estimate.restype=C.c_int
    model.lib.ce_session_close.argtypes=[C.c_void_p]
    native.call('ce_session_open',str(state).encode(),C.byref(model.handle))
    model.metrics.update(serialized_state_bytes=sum(p.stat().st_size for p in files),
        state_size_kind='Actual opened native inference files; text Block or packed CC plus counts; build inputs excluded',
        state_files={str(p):dict(bytes=p.stat().st_size,sha256=baseline.digest(p)) for p in files})
    return model


def worker(args):
    reference=json.loads(Path(args.reference).read_text());case=reference['runs'][args.case]
    directory=Path(args.directory).resolve();directory.mkdir(parents=True,exist_ok=False)
    path=directory/'result.json'
    record=dict(method=args.method,case=args.case,seed=case['seed'],strength=case['strength'],status='building',rows=[],
        reference_sha256=baseline.digest(args.reference),driver_sha256=baseline.digest(__file__),
        baseline_driver_sha256=baseline.digest(baseline.__file__),repeats=args.repeats,
        environment=dict(python=sys.version,platform=platform.platform(),numpy=np.__version__,
            threads={k:os.environ.get(k) for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','VECLIB_MAXIMUM_THREADS')}),
        timing_scope='perf_counter_ns: common SQL parse/numeric IR + existing adapter serialization/parsing/planning/inference/result transfer; warm per-query; no result cache',
        construction_scope='Native: reload frozen state with parity checks. Other methods: fresh construction at original settings.',
        size_scope='Serialized deployed inference state, not RSS; XDB includes source heaps plus all row-id/join indexes; DuckDB isolated statistics bytes unavailable')
    baseline.save(path,record)
    np.random.seed(case['seed'])
    import random
    random.seed(case['seed'])
    try:
        tables=generate(case['seed'],case['strength'],reference['configuration']['keys'])
        for table,frame in tables.items():
            assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==case['table_sha256'][table]
        queries=[q for _,q in workload()]
        for old,query in zip(case['rows'],queries):
            assert sql(query)==old['sql']
            assert query_text(compile_sql(old['sql']))==query_text(query)
        record['input_and_frontend_parity']=True
        with ExitStack() as stack:
            if args.method.startswith('spectral_'):
                model=open_native(case,args.method,Path(args.reference).resolve().parent)
            else:
                model=baseline.construct(args.method,tables,{'key':[(t,'k') for t in tables]},queries,
                                         directory,case['seed'],stack,record)
            if hasattr(model,'close'):stack.callback(model.close)
            record.update(status='running',metrics=model.metrics)
            budgets=args.budgets if args.method=='wanderjoin' else [None]
            # Interleave budget order per query to reduce drift/order effects.
            for qi,(old,query) in enumerate(zip(case['rows'],queries)):
                order=budgets[qi%len(budgets):]+budgets[:qi%len(budgets)]
                for budget in order:
                    row=dict(query=qi,sql=old['sql'],family=old['family'],truth=old['truth'],
                             budget_ms=budget,observations=[],error=None)
                    if budget is not None:model.budget_ms=budget
                    try:
                        model.estimate(compile_sql(old['sql']))  # one untimed warmup
                        for repeat in range(args.repeats):
                            start=time.perf_counter_ns()
                            compiled=compile_sql(old['sql'])
                            parsed=time.perf_counter_ns()
                            value=float(model.estimate(compiled))
                            finished=time.perf_counter_ns()
                            if not math.isfinite(value) or value<0:raise ValueError(('Invalid prediction',value))
                            if args.method.startswith('spectral_'):
                                np.testing.assert_allclose(value,old['estimates'][args.method],rtol=1e-9,atol=1e-6)
                            row['observations'].append(dict(estimate=value,qerror=qerror(value,old['truth']),
                                sql_to_estimate_seconds=(finished-start)/1e9,
                                frontend_seconds=(parsed-start)/1e9,ir_to_estimate_seconds=(finished-parsed)/1e9))
                        estimates=[x['estimate'] for x in row['observations']]
                        row.update(ensemble_estimate=float(np.median(estimates)),
                            ensemble_qerror=qerror(float(np.median(estimates)),old['truth']),
                            ensemble_sql_seconds=sum(x['sql_to_estimate_seconds'] for x in row['observations']),
                            ensemble_ir_seconds=sum(x['ir_to_estimate_seconds'] for x in row['observations']))
                    except NotImplementedError:
                        row.update(status='unsupported',error=traceback.format_exc())
                    except Exception:
                        row.update(status='failed',error=traceback.format_exc())
                    record['rows'].append(row);baseline.save(path,record)
            record.update(status='complete' if all(not r['error'] for r in record['rows']) else 'partial',metrics=model.metrics)
    except Exception:
        record.update(status='setup_failed',error=traceback.format_exc())
    finally:
        baseline.save(path,record)
    from upstream_cleanup import close_training_pools
    close_training_pools()
    print(args.method,case['seed'],case['strength'],record['status'],flush=True)
    return record['status']


def summarize(output,reference):
    import csv
    records=[json.loads(p.read_text()) for p in sorted(output.glob('case*/*/result.json'))]
    summary=[]
    for strength in [None,*reference['configuration']['strengths']]:
        for method in METHODS:
            selected=[r for r in records if r['method']==method and (strength is None or r['strength']==strength)]
            budgets=sorted({row['budget_ms'] for r in selected for row in r['rows']},key=lambda x:-1 if x is None else x)
            for budget in budgets:
                rows=[row for r in selected for row in r['rows'] if row['budget_ms']==budget]
                good=[row for row in rows if not row['error'] and row['observations']]
                observations=[o for row in good for o in row['observations']]
                sizes=[r['metrics']['serialized_state_bytes'] for r in selected if r.get('metrics',{}).get('serialized_state_bytes') is not None]
                for policy in (['single_call','median_of_three'] if method=='wanderjoin' else ['single_call']):
                    single=policy=='single_call'
                    qe=[o['qerror'] for o in observations] if single else [row['ensemble_qerror'] for row in good]
                    ir=[float(np.median([o['ir_to_estimate_seconds'] for o in row['observations']])) for row in good] if single else [row['ensemble_ir_seconds'] for row in good]
                    online=[float(np.median([o['sql_to_estimate_seconds'] for o in row['observations']])) for row in good] if single else [row['ensemble_sql_seconds'] for row in good]
                    item=dict(strength='all' if strength is None else strength,method=method,budget_ms=budget,policy=policy,
                        models=len(selected),queries=len(rows),succeeded=len(good),failed=len(rows)-len(good),
                        retained_bytes_median=float(np.median(sizes)) if sizes else None,
                        retained_bytes_min=min(sizes) if sizes else None,retained_bytes_max=max(sizes) if sizes else None,
                        qerror_median=float(np.median(qe)) if qe else None,qerror_p95=float(np.quantile(qe,.95)) if qe else None,
                        ir_ms_median=float(np.median(ir))*1000 if ir else None,
                        sql_ms_median=float(np.median(online))*1000 if online else None,
                        sql_ms_p95=float(np.quantile(online,.95))*1000 if online else None)
                    summary.append(item)
    baseline.save(output/'comparison.json',dict(rows=summary))
    if summary:
        with (output/'comparison.csv').open('w') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(summary[0]));writer.writeheader();writer.writerows(summary)
    lines=['# Synthetic accuracy–cost comparison','',
        'Fresh, exclusive serial measurements on the frozen synthetic workload. All methods use the same SQL frontend. '
        'IR latency includes adapter serialization and backend parsing/planning/inference. SQL latency additionally includes '
        'the common SQL-to-IR frontend. Timings exclude model loading, construction, validation and one per-query warmup. '
        'Values are medians of per-query medians over three calls. Accuracy for single-call points pools those actual calls; '
        'Wander Join median-of-three accuracy is paired with the sum of all three timed call durations. '
        'XDB buffers are warm. Serialized state is not resident memory. Native predictions are checked against frozen results; '
        'other models are freshly built, so stochastic predictions can differ from the preceding accuracy run.','',
        '## Strong shifts (dependence 0.95)','',
        '| Method | Budget ms | Policy | Queries | Median q-error | p95 q-error | IR ms | SQL ms | State MiB |',
        '|---|---:|---|---:|---:|---:|---:|---:|---:|']
    def fmt(x):return 'N/A' if x is None else f'{x:.4g}'
    for row in summary:
        if row['strength']==.95:
            size=None if row['retained_bytes_median'] is None else row['retained_bytes_median']/2**20
            lines.append(f'| {row["method"]} | {fmt(row["budget_ms"])} | {row["policy"]} | {row["succeeded"]}/{row["queries"]} | {fmt(row["qerror_median"])} | {fmt(row["qerror_p95"])} | {fmt(row["ir_ms_median"])} | {fmt(row["sql_ms_median"])} | {fmt(size)} |')
    lines+=['','State: native uses the actual opened text Block synopsis or packed CC+counts. '
        'XDB includes source heaps, generated sampling row IDs, and all primary/join indexes. '
        'DuckDB isolated optimizer-statistics size is unavailable. PRICE reports original exported statistics, '
        'checkpoint and PostgreSQL statistics export; PostgreSQL runtime/catalog overhead is not isolated. '
        'Algorithm code, interpreter/engine binaries and build-only files are excluded for every method. '
        'State min/max and all-dependence summaries are in comparison.csv/json. '
        'SumRDF range predicates and PRICE upper-end range feature failures remain explicit. '
        'No end-to-end query execution or equal-resource claim.']
    (output/'report.md').write_text('\n'.join(lines)+'\n')


def coordinate(args):
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    reference=json.loads(Path(args.reference).read_text());jobs=[]
    for i,case in enumerate(reference['runs']):
        if args.cases is not None and i not in args.cases:continue
        for method in args.methods:
            directory=output/f'case{i:02d}_seed{case["seed"]}_dependence{case["strength"]:g}'/method
            if (directory/'result.json').exists():
                old=json.loads((directory/'result.json').read_text())
                assert old['driver_sha256']==baseline.digest(__file__),'Changed implementation; use fresh output'
                assert old['status'] in ('complete','partial'),(directory,old['status'])
                continue
            python=str(ROOT/'full_scale_benchmark/reproduction/lp-env/bin/python') if method=='lpbound' else sys.executable
            command=[python,str(Path(__file__)), '--method',method,'--case',str(i),'--directory',str(directory),
                '--reference',str(Path(args.reference).resolve()),'--repeats',str(args.repeats),'--budgets',*map(str,args.budgets)]
            log=output/f'case{i:02d}_{method}.log';job=dict(case=i,method=method,command=command,status='running',log=str(log))
            jobs.append(job);baseline.save(output/'jobs.json',dict(status='running',jobs=jobs))
            print('RUN',i,method,flush=True)
            with log.open('w') as stream:
                child=subprocess.Popen(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True,
                    env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/cardest_pycache',
                             MPLCONFIGDIR='/tmp/cardest-mpl-cache',XDG_CACHE_HOME='/tmp/cardest-cache'))
                try:job.update(exit_code=child.wait(timeout=args.job_timeout),status='finished')
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid,signal.SIGKILL);child.wait();job.update(status='timeout')
            baseline.save(output/'jobs.json',dict(status='running',jobs=jobs));summarize(output,reference)
    baseline.save(output/'jobs.json',dict(status='complete',jobs=jobs));summarize(output,reference)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',default=str(HERE/'results_20261124/results.json'))
    parser.add_argument('--output',default=str(HERE/'costs_20261124_v2'))
    parser.add_argument('--methods',nargs='+',choices=METHODS,default=METHODS)
    parser.add_argument('--cases',nargs='+',type=int)
    parser.add_argument('--method',choices=METHODS)
    parser.add_argument('--case',type=int);parser.add_argument('--directory')
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--budgets',nargs='+',type=int,default=[1,10,100])
    parser.add_argument('--job-timeout',type=int,default=600)
    args=parser.parse_args()
    assert args.repeats==3 and all(b>0 for b in args.budgets)
    if args.method:
        status=worker(args);sys.stdout.flush();sys.stderr.flush();os._exit(0 if status in ('complete','partial') else 1)
    else:coordinate(args)
