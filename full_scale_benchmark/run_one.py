"""Isolated, incremental benchmark worker. Never substitutes archived estimates."""
import argparse
import hashlib
import faulthandler
import platform
import importlib
import json
import math
import os
import sys
import time
import traceback
import random
import copy
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'deps_legacy'))
from common import ROOT, DATASETS, METHODS, QUERY_COUNTS, full, summary, qerror, sql
import numpy as np
import duckdb
import psutil
import optimizer


def adapter(method):
    if method in ('ours','duckdb','wanderjoin'):
        from adapters.local import Ours,DuckDB,WanderJoin
        return dict(ours=Ours,duckdb=DuckDB,wanderjoin=WanderJoin)[method]
    if method=='factorjoin':
        from adapters.learned import FactorJoin
        return FactorJoin
    if method in ('bayescard','deepdb'):
        from adapters.learned import PairwiseEnsemble
        return lambda *a:PairwiseEnsemble(*a,kind=method)
    module=importlib.import_module('adapters.'+method)
    return module.Estimator


def run(args):
    faulthandler.enable();faulthandler.dump_traceback_later(300,repeat=True)
    np.random.seed(args.seed);random.seed(args.seed)
    directory=Path(args.output).resolve()/args.dataset/args.method
    directory.mkdir(parents=True,exist_ok=True)
    path=directory/'result.json'
    if path.exists():raise FileExistsError(f'Existing evidence: {path}; choose a new output directory')
    result=dict(dataset=args.dataset,method=args.method,status='starting',rows=[],metrics={},
                configuration=vars(args),timing_scope='SQL/IR serialization, estimator parsing, query-specific inference preparation and evaluation; no answer caching',
                end_to_end_scope='common external left-deep DP optimizer, cumulative estimated cardinality cost, DuckDB with join reordering disabled')
    if os.environ.get('CARDEST_NATIVE_DUCKDB_LIBRARY'):
        result['end_to_end_scope']='Native patched DuckDB optimizer and physical planner; fresh connected-subset CE and bridge, native prepare, prepared execution; all optimizer passes enabled'
    result['total_query_count']=min(args.limit,QUERY_COUNTS[args.dataset]) if args.limit else QUERY_COUNTS[args.dataset]
    result['environment']=dict(platform=platform.platform(),python=sys.version)
    result['implementation_hashes']={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*HERE.glob('*.py'),*HERE.glob('adapters/*.py'),*HERE.glob('reproduction/*.py'),ROOT/'cpp/tools/native_bridge.cpp']}
    if os.environ.get('CARDEST_NATIVE_DUCKDB_LIBRARY'):
        snapshot=directory/'native_integration_source';snapshot.mkdir(exist_ok=True)
        files=[HERE/'native_optimizer.py',HERE/'optimizer.py',HERE/'run_one.py',
               *[p for p in (HERE/'native_duckdb').iterdir() if p.is_file() and p.suffix in ('.py','.cpp','.hpp','.patch')]]
        result['native_integration_sources']={}
        for source in files:
            name=str(source.relative_to(HERE)).replace('/','__')
            content=source.read_bytes();(snapshot/name).write_bytes(content)
            result['native_integration_sources'][str(source.relative_to(ROOT))]=dict(
                sha256=hashlib.sha256(content).hexdigest(),snapshot=str(snapshot/name))
    def save():
        result['summary']=summary(result['rows'])
        temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n');temporary.replace(path)
    save();estimator=None
    try:
        if args.method=='flat':adapter('flat')() # known artifact gap, no unnecessary data loading
        tables,domains,queries,compiled,*_=full.bench.study.load(args.dataset)
        result['total_query_count']=min(args.limit,len(compiled)) if args.limit else len(compiled)
        result['workload_sha256']=hashlib.sha256(json.dumps([(sql(q),queries[i]['truth']) for i,q in enumerate(compiled)],sort_keys=True).encode()).hexdigest()
        resume_path=getattr(args,'resume_result',None)
        if resume_path:
            resume_path=Path(resume_path).resolve();resumed=json.loads(resume_path.read_text())
            if (resumed['dataset'],resumed['method'],resumed['workload_sha256'])!=(args.dataset,args.method,result['workload_sha256']):raise ValueError('Resume workload mismatch')
            if resumed['configuration']['execution_repeats']!=args.execution_repeats:raise ValueError('Resume repetition mismatch')
            result['rows']=copy.deepcopy(resumed['rows'])
            result['resume_provenance']=dict(source=str(resume_path),sha256=hashlib.sha256(resume_path.read_bytes()).hexdigest(),preserved_indices=[r['index'] for r in resumed['rows'] if r.get('end_to_end')])
        training=full.training_filters(compiled,tables)
        result['source_rows']={t:len(df) for t,df in tables.items()}
        result['source_columns']={t:list(df.columns) for t,df in tables.items()}
        # Executor loading is common to all methods and outside estimator preparation.
        db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
        for t,df in tables.items():
            db.register('input_frame',df);db.execute('CREATE TABLE "'+t+'" AS SELECT * FROM input_frame');db.unregister('input_frame')
        if args.method!='duckdb':db.execute('ANALYZE')
        result['duckdb_version']=duckdb.__version__
        result['stage']='preprocessing';save()
        process=psutil.Process();before=process.memory_info().rss;tick=time.perf_counter()
        configuration=dict(db=db,walks=args.walks,seed=args.seed,training_rows=args.training_rows)
        configuration.update(synopsis_budget_bytes=getattr(args,'synopsis_budget_bytes',31766321),
                             partition_strategy=getattr(args,'partition_strategy','degree_preserved'),
                             preprocess_repeats=getattr(args,'preprocess_repeats',1),
                             sampling_strategy=getattr(args,'sampling_strategy','workload_block'),
                             rows_per_table=getattr(args,'rows_per_table',8192),
                             table_rows=dict(entry.split('=',1) for entry in getattr(args,'table_sample_rows',[])))
        previous=None
        if args.reuse_result:
            if args.method not in ('bayescard','deepdb','lpbound'):raise ValueError('State reload is implemented for BayesCard and DeepDB')
            source=Path(args.reuse_result).resolve();previous=json.loads(source.read_text())
            if (previous['dataset'],previous['method'])!=(args.dataset,args.method):raise ValueError('Checkpoint dataset/method mismatch')
            state=previous.get('inference_state_path',str(source.parent/('lpdata/duckdb/local_benchmark_duckdb.db' if args.method=='lpbound' else 'inference_state.pkl')))
            configuration.update(load_state=state,stored_metrics=previous['metrics'])
            result['preprocessing_source_result']=str(source);result['inference_state_path']=state
            result['inference_state_sha256']=hashlib.sha256(Path(state).read_bytes()).hexdigest()
        estimator=adapter(args.method)(tables,domains,training,directory,configuration)
        result['metrics']=estimator.metrics
        result['metrics']['adapter_reload_wall_seconds' if previous else 'adapter_build_wall_seconds']=time.perf_counter()-tick
        result['metrics']['post_build_rss_delta_bytes']=process.memory_info().rss-before
        result['metrics']['rss_note']='Process RSS delta is diagnostic, not isolated model memory; serialized state is separately labelled.'
        result['status']='running';save()
        selected=range(len(compiled)) if not args.limit else range(min(args.limit,len(compiled)))
        for i in selected:
            if any(r['index']==i for r in result['rows']):continue
            query=compiled[i];truth=queries[i]['truth'];row=dict(index=i,truth=truth,sql=sql(query),estimate=None,error=None)
            if hasattr(estimator,'set_query_sql'):
                estimator.set_query_sql(queries[i]['sql'], len(query[0]))
            try:
                estimator.estimate(query) # untimed warmup; no result retained
                times=[];estimates=[]
                for _ in range(args.repeats):
                    tick=time.perf_counter();value=float(estimator.estimate(query));times.append(time.perf_counter()-tick);estimates.append(value)
                if not math.isfinite(value) or value<0:raise ValueError(('Invalid estimate',value))
                if previous:
                    old=next((r for r in previous['rows'] if r['index']==i and r.get('estimate') is not None),None)
                    if old is not None:
                        matches=math.isclose(value,old['estimate'],rel_tol=1e-8,abs_tol=1e-6)
                        if not matches and not args.allow_inference_policy_change:raise AssertionError(('Reload changed estimate',i,value,old['estimate']))
                        row['checkpoint_estimate_verified']=matches
                        if not matches:row['previous_policy_estimate']=old['estimate']
                if hasattr(estimator,'summary_coverage'): row['conditional_coverage']=estimator.summary_coverage(query)
                row.update(estimate=value,estimation_seconds=float(np.median(times)),estimation_timings=times,estimation_values=estimates,qerror=qerror(value,truth))
            except Exception:row['error']=traceback.format_exc()
            result['rows'].append(row);save();print(args.dataset,args.method,i,row.get('estimate'),row.get('qerror'),flush=True)
        # Finish CE coverage before potentially expensive execution experiments.
        result['stage']='query_execution';save()
        if not args.skip_execution:
            for row in result['rows']:
                if row['estimate'] is None:continue
                e2e=row.get('end_to_end',[])
                if len(e2e)>=args.execution_repeats or any(e['status']!='ok' for e in e2e):continue
                query=compiled[row['index']];truth=row['truth']
                if hasattr(estimator,'set_query_sql'):
                    estimator.set_query_sql(queries[row['index']]['sql'], len(query[0]))
                if resume_path:estimator.estimate(query) # restore warm inference state, outside timing
                for repeat in range(len(e2e),args.execution_repeats):
                    try:e2e.append(optimizer.execute(db,query,estimator,truth,args.query_timeout))
                    except Exception:
                        e2e.append(dict(status='failed_or_timeout',error=traceback.format_exc()));row['end_to_end']=e2e;save();break
                    row['end_to_end']=e2e;save()
                row['end_to_end']=e2e;save()
        result['stage']='finished'
        result['status']='complete' if all(r['error'] is None for r in result['rows']) else 'partial_query_failures'
        if result['status']=='complete' and any(e['status']!='ok' for r in result['rows'] for e in r.get('end_to_end',[])):
            result['status']='partial_execution_failures'
    except Exception:
        result['status']='setup_failed';result['error']=traceback.format_exc();print(result['error'],flush=True)
    finally:
        if estimator is not None and hasattr(estimator,'close'):estimator.close()
        save();faulthandler.cancel_dump_traceback_later()
        if getattr(args, 'exit_after_final_save', False):
            # Dedicated legacy workers can spin in interpreter/extension teardown.
            # This opt-in exit is after all persisted measurements, never timed.
            from reproduction.upstream_cleanup import close_training_pools
            close_training_pools()
            sys.stdout.flush();sys.stderr.flush()
            os._exit(0 if result['status']=='complete' else 1)
    return 0 if result['status']=='complete' else 1


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('dataset',choices=DATASETS);p.add_argument('method',choices=METHODS)
    p.add_argument('--output',required=True);p.add_argument('--repeats',type=int,default=3)
    p.add_argument('--execution-repeats',type=int,default=3);p.add_argument('--query-timeout',type=float,default=30)
    p.add_argument('--limit',type=int,default=0);p.add_argument('--skip-execution',action='store_true')
    p.add_argument('--allow-inference-policy-change',action='store_true',help='Record differences from an old cached/variant-selection policy instead of asserting prediction parity')
    p.add_argument('--reuse-result',help='Reload a saved BayesCard/DeepDB model; preserve and attribute its measured build metrics')
    p.add_argument('--walks',type=int,default=1000);p.add_argument('--seed',type=int,default=17)
    p.add_argument('--training-rows',type=int,default=100000)
    p.add_argument('--partition-strategy',choices=['frequency','spectral','degree_preserved','heavy','rank32',
        'voptimal_degrees','voptimal_degrees_pc1','voptimal_profiles','voptimal_profiles_pc1','serial_voptimal','end_biased','compressed','maxdiff','factorjoin_greedy',
        'characteristic_sets','sumrdf_typed','mhist_profile','stholes_profile'],default='degree_preserved')
    p.add_argument('--sampling-strategy',choices=['workload_block','block','nested_block','uniform','conditional','conditional_budget','conditional_unlimited'],default='workload_block')
    p.add_argument('--rows-per-table',type=int,default=8192)
    p.add_argument('--synopsis-budget-bytes',type=int,default=31766321,help='Deployment cap for conditional summaries; default is the prior IMDb 8192-row synopsis size')
    p.add_argument('--table-sample-rows',action='append',default=[],metavar='TABLE=ROWS')
    p.add_argument('--preprocess-repeats',type=int,default=1,help='Additional warmed native builds after the initial build; ablations use zero')
    raise SystemExit(run(p.parse_args()))
