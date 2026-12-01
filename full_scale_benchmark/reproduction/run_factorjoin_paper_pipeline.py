"""Fresh STATS-100 and original JOB sampling on JOB-light; preserve old results."""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[2];HERE=ROOT/'full_scale_benchmark';REP=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from common import full,sql,subset,qerror,summary
from optimizer import connected,execute
from factorjoin_progressive import Progressive


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,data):
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n');tmp.replace(path)


def prepare_stats(out):
    from run_original import recipes
    from original_transfer import export_source
    artifact=out/'artifact';artifact.mkdir()
    source=export_source('factorjoin',artifact)
    stages=recipes('factorjoin',source,artifact,None,sys.executable)
    stages=[(name,[token.replace('model_stats_greedy_200.pkl','model_stats_greedy_100.pkl') if token!='200' else '100' for token in command]) for name,command in stages]
    manifest=dict(method='FactorJoin',track='original-artifact-cli',configuration='stats, greedy100, n_dim_dist2',stages=[])
    env=dict(os.environ,PYTHONPATH=str(REP/'deps_factorjoin'))
    for name,command in stages:
        start=time.perf_counter()
        with (artifact/(name+'.log')).open('x') as log:
            result=subprocess.run(command,cwd=source,env=env,stdout=log,stderr=subprocess.STDOUT)
        manifest['stages'].append(dict(name=name,command=command,status='exited_successfully' if result.returncode==0 else 'failed',exit_code=result.returncode,wall_seconds=time.perf_counter()-start))
        write(artifact/'manifest.json',manifest)
        if result.returncode: raise RuntimeError(('Original STATS100 stage failed',name,str(artifact/(name+'.log'))))
    return artifact


def worker(args):
    import duckdb
    import numpy as np
    random.seed(17);np.random.seed(17)
    out=args.output/args.dataset;out.mkdir(parents=True,exist_ok=False)
    result=dict(dataset=args.dataset,method='factorjoin_stats100' if args.dataset=='stats' else 'factorjoin_job_sampling100',status='setup',rows=[],
        environment=dict(platform=platform.platform(),python=sys.version,duckdb=duckdb.__version__),
        protocol=dict(repeats=3,execution_repeats=3,query_timeout=60,seed=17,
            full_query_latency='Fresh single-query call after warmup; includes online sample filtering for JOB',
            batch_latency='All connected subplans from one query; native JOB progressive routine or 2D-compatible STATS reuse',
            e2e='Shared left-deep optimizer and DuckDB; online sample work included; plan/result verification outside execution timing'),
        implementation_hashes={str(p.relative_to(ROOT)):digest(p) for p in (Path(__file__),REP/'factorjoin_job_sampling.py',REP/'factorjoin_progressive.py',HERE/'optimizer.py')})
    path=out/'result.json'
    def save(): result['summary']=summary(result['rows']);write(path,result)
    save();estimator=None;db=None
    try:
        artifact=prepare_stats(out) if args.dataset=='stats' else None
        tables,domains,queries,compiled,*_=full.bench.study.load(args.dataset)
        result['total_query_count']=len(compiled)
        result['workload_sha256']=hashlib.sha256(json.dumps([(sql(q),queries[i]['truth']) for i,q in enumerate(compiled)],sort_keys=True).encode()).hexdigest()
        pg_reference=HERE/'results/postgres_native_fixed_20261125'/args.dataset/'postgres/result.json'
        pg=json.loads(pg_reference.read_text())
        assert result['workload_sha256']==pg['workload_sha256']
        if args.dataset=='stats':
            from factorjoin_stats import OriginalFactorJoin
            base=OriginalFactorJoin(tables,domains,None,out,None,artifact,model_name='model_stats_greedy_100.pkl',implementation='Unmodified original STATS CLI, BN single-table estimates, greedy100 bins and 2D factors')
            estimator=Progressive(base)
        else:
            from factorjoin_job_sampling import JobSampling
            estimator=JobSampling.reload(args.job_artifacts/args.dataset,out) if args.job_artifacts else JobSampling(tables,domains,out,bins=100,pg_reference=pg_reference)
        result['metrics']=dict(estimator.metrics);result['status']='running';save()
        db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
        for table,frame in tables.items():
            db.register('input_frame',frame);db.execute('CREATE TABLE "'+table+'" AS SELECT * FROM input_frame');db.unregister('input_frame')
        db.execute('ANALYZE')
        indices=range(min(args.limit,len(compiled))) if args.limit else range(len(compiled))
        for index in indices:
            query=compiled[index];truth=queries[index]['truth']
            row=dict(index=index,truth=truth,sql=sql(query),estimate=None,error=None,end_to_end=[])
            result['rows'].append(row)
            if hasattr(estimator,'set_query_sql'): estimator.set_query_sql(queries[index]['sql'],len(query[0]))
            masks=[m for m in sorted(range(1,1<<len(query[0])),key=lambda m:(bin(m).count('1'),m)) if connected(query,m)]
            try:
                estimator.estimate(query)
                times=[];values=[];details=[]
                for _ in range(3):
                    start=time.perf_counter();value=float(estimator.estimate(query));times.append(time.perf_counter()-start);values.append(value)
                    if hasattr(estimator,'last_details'): details.append(dict(estimator.last_details))
                assert all(math.isfinite(v) and v>=0 for v in values)
                assert all(math.isclose(v,values[0],rel_tol=1e-10,abs_tol=1e-7) for v in values)
                row.update(estimate=values[-1],qerror=qerror(values[-1],truth),estimation_seconds=statistics.median(times),estimation_timings=times,estimation_values=values)
                if details: row['online_estimation_details']=details
                batches=[];batch_details=[]
                for _ in range(3):
                    start=time.perf_counter();batch=estimator.estimate_subplans(query,masks);batches.append(time.perf_counter()-start)
                    assert len(batch)==len(masks)
                    assert all(math.isfinite(v) and v>=0 for v in batch.values())
                    assert math.isclose(batch[masks[-1]],values[-1],rel_tol=1e-10,abs_tol=1e-7),('Full/batch prediction mismatch',index,values[-1],batch[masks[-1]])
                    batch_details.append(dict(estimator.last_subplan_trace))
                row.update(all_subplan_estimation_seconds=statistics.median(batches),all_subplan_estimation_timings=batches,batch_details=batch_details)
                # Independently recompute each subset outside timing. Native JOB
                # uses fresh sample queries and original factor arithmetic.
                direct={m:float(estimator.estimate(subset(query,m))) for m in masks}
                isolated=direct
                policy='independent standalone subqueries'
                if hasattr(estimator,'audit_native_batch'):
                    direct=estimator.audit_native_batch(query,masks)
                    policy='Direct original get_cardinality_bound_all with identical full-query context and prefix requests'
                row['subplan_audit']=dict(subplans=len(masks),independent=direct,progressive=batch,
                    reference_policy=policy,
                    isolated_query_estimates={m:v if math.isfinite(v) else str(v) for m,v in isolated.items()},
                    isolated_query_mismatches=[m for m in masks if not math.isclose(isolated[m],batch[m],rel_tol=1e-9,abs_tol=1e-6)],
                    matches=all(math.isclose(direct[m],batch[m],rel_tol=1e-9,abs_tol=1e-6) for m in masks))
                assert row['subplan_audit']['matches'],('Subplan inference mismatch',index)
                save()
                if not args.skip_execution:
                    for _ in range(3):
                        try:
                            executed=execute(db,query,estimator,truth,60.)
                            assert all(math.isclose(executed['progressive_estimation']['estimates'][str(m)],batch[m],rel_tol=1e-9,abs_tol=1e-6) for m in masks)
                            row['end_to_end'].append(executed)
                        except Exception:
                            row['end_to_end'].append(dict(status='failed_or_timeout',error=traceback.format_exc()))
                            break
                        save()
            except Exception: row['error']=traceback.format_exc()
            save();print(args.dataset,index,'ok' if row['error'] is None else row['error'],flush=True)
        result['status']='complete' if all(r['error'] is None and (args.skip_execution or len(r['end_to_end'])==3 and all(e['status']=='ok' for e in r['end_to_end'])) for r in result['rows']) else 'partial_failures'
    except Exception:
        result['status']='setup_failed';result['error']=traceback.format_exc();print(result['error'],flush=True)
    finally:
        if estimator is not None and hasattr(estimator,'close'): estimator.close()
        if db is not None: db.close()
        save()
    return int(result['status']!='complete')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--datasets',nargs='+',choices=['stats','imdb_full','imdb_1pct'],default=['stats','imdb_full','imdb_1pct'])
    parser.add_argument('--dataset',choices=['stats','imdb_full','imdb_1pct'])
    parser.add_argument('--limit',type=int,default=0)
    parser.add_argument('--skip-execution',action='store_true')
    parser.add_argument('--job-artifacts',type=Path,help='Reload original trained sampling models and the same fixed sample tables from an earlier campaign')
    parser.add_argument('--reuse-stats',type=Path,help='Explicit completed STATS100 result to retain without retraining or retiming')
    parser.add_argument('--preserve-results',type=Path,nargs='*',default=[],help='Additional earlier attempts to hash-check without modification')
    args=parser.parse_args();args.output=args.output.resolve()
    if args.dataset: return worker(args)
    args.output.mkdir(parents=True,exist_ok=False)
    snapshots=args.output/'implementation_snapshot';snapshots.mkdir()
    for file in (Path(__file__),REP/'factorjoin_job_sampling.py',REP/'factorjoin_progressive.py',HERE/'optimizer.py'):
        shutil.copy2(file,snapshots/file.name)
    protected={}
    selection=HERE/'results/conditional_paper_sources.json';protected[str(selection)]=digest(selection)
    selected=json.loads(selection.read_text())
    for ds in ('stats','imdb_full','imdb_1pct'):
        old=Path(selected[ds]['sources']['factorjoin']['source'])
        if not old.is_absolute(): old=ROOT/old
        for path in (old,HERE/'results/factorjoin_progressive_20261125'/ds/'independent.json',HERE/'results/factorjoin_progressive_20261125'/ds/'progressive.json',HERE/'results/postgres_native_fixed_20261125'/ds/'postgres/result.json'):
            protected[str(path)]=digest(path)
    write(args.output/'preserved_sources.json',protected)
    for file in args.preserve_results:
        file=file.resolve();protected[str(file)]=digest(file)
    if args.reuse_stats:
        args.reuse_stats=args.reuse_stats.resolve()
        old_stats=json.loads(args.reuse_stats.read_text())
        assert old_stats['dataset']=='stats' and old_stats['status']=='complete' and len(old_stats['rows'])==146
        protected[str(args.reuse_stats)]=digest(args.reuse_stats)
    if args.job_artifacts:
        args.job_artifacts=args.job_artifacts.resolve()
        for ds in ('imdb_full','imdb_1pct'):
            old=args.job_artifacts/ds/'result.json';protected[str(old)]=digest(old)
            model=Path(json.loads(old.read_text())['metrics']['model_path']);protected[str(model)]=digest(model)
    write(args.output/'preserved_sources.json',protected)
    env=dict(os.environ,PYTHONHASHSEED='0',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',NUMBA_NUM_THREADS='1')
    env['PYTHONPATH']=str(REP/'deps_factorjoin')
    jobs=[]
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        print('Waiting for exclusive benchmark window',flush=True);fcntl.flock(lock,fcntl.LOCK_EX)
        for ds in args.datasets:
            if ds=='stats' and args.reuse_stats:
                jobs.append(dict(dataset=ds,exit_code=0,reused_source=str(args.reuse_stats),source_sha256=digest(args.reuse_stats)))
                write(args.output/'jobs.json',jobs);print('RETAIN completed STATS100',flush=True);continue
            command=[sys.executable,str(Path(__file__).resolve()),'--dataset',ds,'--output',str(args.output),'--limit',str(args.limit)]
            if args.job_artifacts: command+=['--job-artifacts',str(args.job_artifacts)]
            if args.skip_execution: command.append('--skip-execution')
            print('START',ds,flush=True)
            with (args.output/(ds+'.log')).open('x') as log:
                child=subprocess.run(command,env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            jobs.append(dict(dataset=ds,exit_code=child.returncode));write(args.output/'jobs.json',jobs)
            print('END',ds,child.returncode,flush=True)
    unchanged={name:digest(Path(name))==value for name,value in protected.items()}
    write(args.output/'preservation_validation.json',unchanged);assert all(unchanged.values())
    return int(any(job['exit_code'] for job in jobs))


if __name__=='__main__': raise SystemExit(main())
