"""Preserved-model, paired independent/progressive FactorJoin campaign."""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import platform
import statistics
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'
sys.path.insert(0,str(HERE))
from common import DATASETS,full,sql,subset,summary,qerror
from optimizer import connected,execute
from factorjoin_progressive import Progressive


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value):
    temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
    temp.replace(path)


def load_base(dataset,tables,reference):
    record=json.loads(reference.read_text())
    if dataset in ('stats','imdb_full'):
        from factorjoin_stats import OriginalFactorJoin
        artifact=Path(record['metrics']['source_training_manifest']).parent
        model_name='model_stats_greedy_200.pkl' if dataset=='stats' else 'model_imdb-light_fixed_start_key_200.pkl'
        base=OriginalFactorJoin(tables,None,None,None,None,artifact,model_name=model_name,
                              implementation=record['metrics']['implementation'])
        model_path=artifact/'models'/model_name
    else:
        artifact=reference.parent
        sys.path.insert(0,str(ROOT/'full_scale_benchmark/reproduction/deps_factorjoin'))
        sys.path.insert(0,str(artifact/'source'))
        import Join_scheme.data_prepare  # Required upstream circular import order.
        from original_transfer import FactorJoin
        from adapters.learned import Names
        base=FactorJoin.__new__(FactorJoin)
        base.names=Names(tables)
        transport=json.loads((artifact/'transport.json').read_text())
        assert base.names.tables==transport['tables'] and base.names.columns==transport['columns']
        base.schema=pickle.loads((artifact/'schema.pkl').read_bytes())
        base.parents={}
        for rel in base.schema.relationships:
            base.parents[rel.start,rel.start_attr]=(rel.end,rel.end_attr)
            base.parents[rel.end,rel.end_attr]=(rel.end,rel.end_attr)
        base.integrity=transport['integrity']
        base.invalid_parents={tuple(r['child']) for r in base.integrity if r['missing']}
        models=list((artifact/'models').glob('model_*.pkl'))
        assert len(models)==1,models
        model_path=models[0]
        base.model=pickle.loads(model_path.read_bytes())
        view=artifact/'pair_bucket_views.pkl'
        base.pair_views=pickle.loads(view.read_bytes()) if view.exists() else {}
        for bn in base.model.bns.values(): bn.init_inference_method()
        base.metrics=dict(record['metrics'])
    base.metrics=dict(base.metrics,source_result=str(reference),source_result_sha256=digest(reference),
                      model_path=str(model_path),model_sha256=digest(model_path),
                      preprocessing_policy='Reload preserved trained model; historical build costs attributed, no training rerun')
    return base


def worker(args):
    import duckdb
    import numpy as np
    out=args.output/args.dataset
    out.mkdir(parents=True,exist_ok=False)
    selection=json.loads((ROOT/'full_scale_benchmark/results/conditional_paper_sources.json').read_text())
    reference=Path(selection[args.dataset]['sources']['factorjoin']['source'])
    if not reference.is_absolute(): reference=ROOT/reference
    expected=selection[args.dataset]['sources']['factorjoin']['sha256']
    assert digest(reference)==expected
    historical=json.loads(reference.read_text())
    tables,domains,queries,compiled,*_=full.bench.study.load(args.dataset)
    assert len(historical['rows'])==len(compiled)
    for i,query in enumerate(compiled):
        assert historical['rows'][i]['sql']==sql(query)
        assert historical['rows'][i]['truth']==queries[i]['truth']
    base=load_base(args.dataset,tables,reference)
    prog=Progressive(base)
    estimators={'independent':base,'progressive':prog}
    records={mode:dict(dataset=args.dataset,method='factorjoin_'+mode,status='running',rows=[],
        metrics=dict(estimator.metrics),reference_source=str(reference),reference_sha256=expected,
        environment=dict(platform=platform.platform(),python=sys.version,duckdb=duckdb.__version__),
        workload_sha256=hashlib.sha256(json.dumps([(sql(q),queries[i]['truth']) for i,q in enumerate(compiled)],sort_keys=True).encode()).hexdigest(),
        protocol=dict(repeats=3,execution_repeats=3,timeout_seconds=60,seed=17,
            scheduling='Independent and progressive alternate first position by query/repetition; shared DuckDB database',
            ce_scope='Standalone full-query inference; progressive reuse has no prior subplans here',
            batch_scope='All connected subplans, including serialization/preparation and query-local cache construction',
            e2e_scope='Shared left-deep DP and DuckDB; includes online CE and search; verification outside timing'),
        implementation_hashes={str(p.relative_to(ROOT)):digest(p) for p in
            (Path(__file__),HERE/'reproduction/factorjoin_progressive.py',HERE/'optimizer.py',HERE/'reproduction/factorjoin_stats.py',HERE/'reproduction/original_transfer.py',HERE/'reproduction/factorjoin_bridge.py')})
        for mode,estimator in estimators.items()}
    def save():
        for mode,record in records.items():
            record['summary']=summary(record['rows'])
            write(out/(mode+'.json'),record)
    db=duckdb.connect()
    db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
    for table,frame in tables.items():
        db.register('input_frame',frame)
        db.execute('CREATE TABLE "'+table+'" AS SELECT * FROM input_frame')
        db.unregister('input_frame')
    db.execute('ANALYZE')
    save()
    indices=range(min(args.limit,len(compiled))) if args.limit else range(len(compiled))
    try:
        for i in indices:
            query=compiled[i];truth=queries[i]['truth']
            if hasattr(base,'set_query_sql'): base.set_query_sql(queries[i]['sql'],len(query[0]))
            masks=[m for m in sorted(range(1,1<<len(query[0])),key=lambda m:(bin(m).count('1'),m)) if connected(query,m)]
            common=dict(index=i,truth=truth,sql=sql(query),estimate=None,error=None,end_to_end=[])
            rows={mode:dict(common,end_to_end=[]) for mode in records}
            for mode in records: records[mode]['rows'].append(rows[mode])
            try:
                independent={m:float(base.estimate(subset(query,m))) for m in masks}
                batch=prog.estimate_subplans(query,masks)
                for m in masks:
                    if not math.isclose(independent[m],batch[m],rel_tol=1e-12,abs_tol=1e-8):
                        raise AssertionError(('Progressive subplan mismatch',i,m,independent[m],batch[m]))
                audit=dict(subplans=len(masks),all_subplan_estimates_match=True,
                    independent=independent,progressive=batch,reuse=dict(prog.last_subplan_trace))
                for row in rows.values(): row['subplan_audit']=audit
                # Independent full-query estimates remain a distinct measurement
                # from all-subplan inference. No batch answers serve these calls.
                base.estimate(query)
                times={mode:[] for mode in records};values={mode:[] for mode in records}
                batch_times={mode:[] for mode in records}
                for repeat in range(3):
                    order=list(records) if (i+repeat)%2==0 else list(reversed(records))
                    for mode in order:
                        start=time.perf_counter();value=float(estimators[mode].estimate(query))
                        times[mode].append(time.perf_counter()-start);values[mode].append(value)
                    for mode in order:
                        start=time.perf_counter()
                        if mode=='progressive': measured=prog.estimate_subplans(query,masks)
                        else: measured={m:float(base.estimate(subset(query,m))) for m in masks}
                        batch_times[mode].append(time.perf_counter()-start)
                        assert all(math.isclose(measured[m],independent[m],rel_tol=1e-12,abs_tol=1e-8) for m in masks)
                old=historical['rows'][i]
                for mode,row in rows.items():
                    value=values[mode][-1]
                    assert math.isfinite(value) and value>=0
                    row.update(estimate=value,qerror=qerror(value,truth),estimation_seconds=statistics.median(times[mode]),
                        estimation_timings=times[mode],estimation_values=values[mode],
                        all_subplan_estimation_seconds=statistics.median(batch_times[mode]),
                        all_subplan_estimation_timings=batch_times[mode],progressive_full_estimate=batch[masks[-1]],
                        progressive_full_qerror=qerror(batch[masks[-1]],truth),
                        historical_estimate=old.get('estimate'),historical_estimate_matches=math.isclose(value,old['estimate'],rel_tol=1e-8,abs_tol=1e-6))
                save()
                if not args.skip_execution:
                    for repeat in range(3):
                        for mode in (list(records) if (i+repeat)%2==0 else list(reversed(records))):
                            try:
                                result=execute(db,query,estimators[mode],truth,60.)
                                if mode=='progressive':
                                    assert all(math.isclose(result['progressive_estimation']['estimates'][str(m)],independent[m],rel_tol=1e-12,abs_tol=1e-8) for m in masks)
                                rows[mode]['end_to_end'].append(result)
                            except Exception:
                                rows[mode]['end_to_end'].append(dict(status='failed_or_timeout',error=traceback.format_exc()))
                        save()
            except Exception:
                for row in rows.values(): row['error']=traceback.format_exc()
            save()
            print(args.dataset,i,'ok' if rows['progressive']['error'] is None else rows['progressive']['error'],flush=True)
        for record in records.values():
            record['status']='complete' if all(r['error'] is None and (args.skip_execution or len(r['end_to_end'])==3 and all(e['status']=='ok' for e in r['end_to_end'])) for r in record['rows']) else 'partial_failures'
        assert digest(reference)==expected,'Historical results changed'
    finally:
        save();db.close()
    return int(any(r['status']!='complete' for r in records.values()))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--datasets',nargs='+',choices=DATASETS,default=list(DATASETS))
    p.add_argument('--dataset',choices=DATASETS,help=argparse.SUPPRESS)
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--skip-execution',action='store_true')
    args=p.parse_args();args.output=args.output.resolve()
    if args.dataset: return worker(args)
    args.output.mkdir(parents=True,exist_ok=False)
    protected={}
    selection=ROOT/'full_scale_benchmark/results/conditional_paper_sources.json'
    protected[str(selection)]=digest(selection)
    for ds in DATASETS:
        path=Path(json.loads(selection.read_text())[ds]['sources']['factorjoin']['source'])
        if not path.is_absolute(): path=ROOT/path
        protected[str(path)]=digest(path)
        pg=ROOT/'full_scale_benchmark/results/postgres_native_fixed_20261125'/ds/'postgres/result.json'
        protected[str(pg)]=digest(pg)
    write(args.output/'preserved_sources.json',protected)
    env=dict(os.environ,PYTHONHASHSEED='0',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',NUMBA_NUM_THREADS='1')
    jobs=[]
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        print('Waiting for exclusive benchmark window',flush=True)
        fcntl.flock(lock,fcntl.LOCK_EX)
        for ds in args.datasets:
            command=[sys.executable,str(Path(__file__).resolve()),'--dataset',ds,'--output',str(args.output),'--limit',str(args.limit)]
            if args.skip_execution: command.append('--skip-execution')
            print('START',ds,flush=True)
            with (args.output/(ds+'.log')).open('x') as log:
                child=subprocess.run(command,env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            jobs.append(dict(dataset=ds,exit_code=child.returncode))
            write(args.output/'jobs.json',jobs)
            print('END',ds,child.returncode,flush=True)
    unchanged={path:digest(Path(path))==expected for path,expected in protected.items()}
    write(args.output/'preservation_validation.json',unchanged)
    assert all(unchanged.values())
    return int(any(j['exit_code'] for j in jobs))


if __name__=='__main__': raise SystemExit(main())
