"""Fresh, blocked STATS-CEB E2E; PK+FK; warmups and native anchors."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import random
import signal
import statistics
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
ANCHORS=(17,37,80,145)
STOP=False


def now():return datetime.now(timezone.utc).isoformat()
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,d):
    p.parent.mkdir(parents=True,exist_ok=True)
    t=p.with_suffix('.tmp');t.write_text(json.dumps(d,indent=2,allow_nan=False)+'\n');t.replace(p)


def request_stop(*_):
    global STOP
    STOP=True


def successes(d):
    return {r['index']:r for r in d.get('rows',[]) if len(r.get('end_to_end',[]))==3 and all(t['status']=='ok' and t.get('truth_verified') for t in r['end_to_end'])}


def refresh(out,manifest):
    records={}
    for method in manifest['method_order']:
        p=out/method/'result.json'
        if p.exists():records[method]=json.loads(p.read_text())
    cc=successes(records.get('conditional',{}));summary=[]
    lines=['# DuckDB: warmed STATS-CEB PK+FK rerun','',
        f"Status: **{manifest['status']}**. Heartbeat: {now()}",
        f"Method-block order: {' → '.join(manifest['method_order'])}; shuffle seed {manifest['seed']}.",
        '146 STATS-CEB queries on the common eight-table projection. DuckDB 1.4.5 optimizes and executes every query. PostgreSQL is used only to obtain fresh estimates.',
        '', 'One independent execution warmup per query/method; three timed repetitions; 60-second prepare/execution limit. Fresh connected-subset CE, map transport, native prepare and execution count toward E2E. Data/index/model loading, EXPLAIN audits, warmups and controls are excluded. Timed repetitions and controls are unprofiled; untimed warmup profiles validate executed estimates. One planning/execution thread, 8 GB DuckDB memory limit.', '',
        '| Estimator | Progress | Successful queries | E2E total (s) | Execution total (s) | CC E2E / method | CC execution / method | Matched | Median E2E speed-up | Geomean E2E speed-up | Median execution speed-up | Geomean execution speed-up |',
        '|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for method in manifest['method_order']:
        d=records.get(method,{});good=successes(d)
        med=lambda row,key:statistics.median(t[key] for t in row['end_to_end'])
        total=lambda rows,key:sum(med(r,key) for r in rows.values())
        ids=sorted(cc.keys() & good.keys())
        item=dict(method=method,status=d.get('status','pending'),successful_queries=len(good),
            active=d.get('active'),e2e_total_seconds=total(good,'total_seconds'),
            execution_total_seconds=total(good,'execution_seconds'),matched_queries=len(ids),
            result=str(out/method/'result.json'))
        for key,label in (('total_seconds','e2e'),('execution_seconds','execution')):
            ratios=[med(cc[i],key)/med(good[i],key) for i in ids]
            if ratios:
                item[label+'_speedup_total']=sum(med(cc[i],key) for i in ids)/sum(med(good[i],key) for i in ids)
                item[label+'_speedup_median']=statistics.median(ratios)
                item[label+'_speedup_geomean']=math.exp(statistics.mean(math.log(x) for x in ratios))
                item['cc_'+label+'_speedup_over_method']=1/item[label+'_speedup_total']
        summary.append(item)
        f=lambda key: f'{item[key]:.4f}' if key in item else '—'
        phase=str(d.get('active') or d.get('status','pending'))
        lines.append(f"| {method} | {phase} | {len(good)}/146 | {item['e2e_total_seconds']:.3f} | {item['execution_total_seconds']:.3f} | {f('e2e_speedup_total')} | {f('execution_speedup_total')} | {len(ids)} | {f('e2e_speedup_median')} | {f('e2e_speedup_geomean')} | {f('execution_speedup_median')} | {f('execution_speedup_geomean')} |")
    lines+=['','Totals sum per-query medians of three repetitions. Ratios use identical successful query instances; >1 means the named method is faster than CC. Partial totals/ratios are provisional. No imputed successful times for failures.','',
        'For CC’s paper-style advantage over a comparator, use comparator total / CC total (the reciprocal of the total-time columns above):','',
        '| Comparator | Matched queries | Comparator E2E / CC E2E | Comparator execution / CC execution |',
        '|---|---:|---:|---:|']
    for item in summary:
        if item['method']=='conditional':continue
        a=item.get('cc_e2e_speedup_over_method');b=item.get('cc_execution_speedup_over_method')
        lines.append(f"| {item['method']} | {item['matched_queries']} | {f'{a:.4f}' if a else '—'} | {f'{b:.4f}' if b else '—'} |")
    lines+=['',
        '## Native-control drift checks','',
        'Native DuckDB CE, with the injection map cleared, on fixed queries 17, 37, 80 and 145 before and after each block. Each panel has one warmup and three timed executions per control. Drift is reported, not used to rescale measurements. Stable controls do not prove absence of ordering effects.','',
        '| Estimator block / segment | Pre execution total (s) | Post execution total (s) | Post/pre | Flag (>5% change) |',
        '|---|---:|---:|---:|---|']
    for method,d in records.items():
        for segment in d.get('segments',[]):
            before=segment.get('controls_before');after=segment.get('controls_after')
            metric=lambda panel:sum(statistics.median(x['execution_seconds'] for x in row['timings']) for row in panel['rows'])
            a=metric(before) if before else None;b=metric(after) if after else None
            ratio=b/a if a and b else None
            lines.append(f"| {method} / {segment['number']} | {a:.4f} | {f'{b:.4f}' if b is not None else 'pending'} | {f'{ratio:.4f}' if ratio else '—'} | {str(abs(ratio-1)>.05) if ratio else 'pending'} |" if a is not None else f'| {method} / {segment["number"]} | pending | pending | — | pending |')
    lines+=['','## Injection validation','',
        'Every warmup and timed call independently verifies native optimizer reads and physical scan/join estimates; all COUNTs are checked against truth. FactorJoin uses the immutable original greedy100, 2D BN with query-local factor/parser reuse; original same-model bound parity is checked before each query. Historical 200-bin and older 100-bin rows remain separate.','',
        '| Method | Timed prepare reads verified | Timed EXPLAIN estimates verified | Warmup executed estimates verified | Original FactorJoin parity queries |',
        '|---|---:|---:|---:|---:|']
    for method,d in records.items():
        samples=[t for r in d.get('rows',[]) for t in r.get('end_to_end',[]) if t['status']=='ok']
        reads=sum(t.get('native_trace_values_verified',0) for t in samples)
        operators=sum(len(t.get('physical_estimates_verified',[])) for t in samples)
        executed=sum(w.get('executed_physical_estimates_verified',0) for r in d.get('rows',[]) for w in r.get('warmups',[]))
        parity=sum(r.get('original_factorjoin_parity',{}).get('passed',False) for r in d.get('rows',[]))
        lines.append(f'| {method} | {reads} | {operators} | {executed} | {parity if method=="factorjoin" else "n/a"} |')
    lines+=['','The 5% flag is a practical drift indicator, not a statistical confidence test. Inspect the raw per-control records for query-specific movement.','',
        '[Preserved historical comparison](../native_duckdb_indexed_20261126/comparison.md) · [Prior STATS injection audit](../duckdb_stats_injection_audit_20261127/progress.md)','']
    save(out/'summary.json',dict(status=manifest['status'],updated_utc=now(),rows=summary))
    temp=out/'progress.md.tmp';temp.write_text('\n'.join(lines));temp.replace(out/'progress.md')


def controls(db,compiled,queries):
    from common import sql
    result=dict(started_utc=now(),rows=[])
    for index in ANCHORS:
        if STOP:break
        statement=sql(compiled[index]);truth=int(queries[index]['truth'])
        row=dict(index=index,sql=statement,truth=truth,timings=[])
        for repeat in range(-1,3):
            db.install({});started=time.perf_counter();prepared=db.prepare(statement);planning=time.perf_counter()-started
            assert not db.trace(),'Native anchor consumed external estimates'
            started=time.perf_counter()
            try:count=int(db.execute_prepared(prepared)[0][0])
            finally:db.destroy_prepared(prepared)
            elapsed=time.perf_counter()-started;assert count==truth
            if repeat>=0:row['timings'].append(dict(repetition=repeat,execution_seconds=elapsed,native_planning_seconds=planning,result_count=count,truth_verified=True))
        result['rows'].append(row)
    result['finished_utc']=now()
    return result


def worker(args):
    import duckdb
    from common import full,sql
    import native_optimizer as native
    from native_duckdb.connection import Connection
    from native_duckdb.indexed_executor import build_indexes
    from native_duckdb.run_matrix import cpp
    from native_duckdb.saved_estimators import load
    out=args.output.resolve();directory=out/args.worker;directory.mkdir(exist_ok=True)
    path=directory/'result.json'
    manifest=json.loads((out/'campaign.json').read_text())
    result=json.loads(path.read_text()) if path.exists() else dict(dataset='stats',method=args.worker,rows=[],segments=[],configuration=manifest['configuration'])
    assert result['configuration']==manifest['configuration'],'Cannot mix protocols'
    result.update(status='loading',active=dict(phase='data_and_model_loading'));save(path,result)
    db=estimator=original=None
    try:
        tables,domains,queries,compiled,*_=full.bench.study.load('stats')
        identities=[(sql(q),int(queries[i]['truth'])) for i,q in enumerate(compiled)]
        workload=hashlib.sha256(json.dumps(identities,sort_keys=True).encode()).hexdigest()
        if 'workload_sha256' in result:assert result['workload_sha256']==workload
        result['workload_sha256']=workload
        for row in result['rows']:assert (row['sql'],row['truth'])==identities[row['index']]
        # Preserve all source SQL types, NULLs and large encoded timestamps
        # through the same exact-snapshot bridge used by the audited engine.
        original=duckdb.connect()
        original.execute('SET threads=1');original.execute("SET memory_limit='8GB'")
        for table,frame in tables.items():
            original.register('input_frame',frame)
            original.execute(f'CREATE TABLE "{table}" AS SELECT * FROM input_frame')
            original.unregister('input_frame')
        original.execute('ANALYZE')
        os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']=manifest['configuration']['library']
        db=native.connection(original)
        db.query('PRAGMA disable_profiling')
        treatment=build_indexes(db,'stats','pk_fk')
        db.metadata.update(profiling_enabled=False,index_treatment=treatment)
        if args.worker=='conditional':
            selected=json.loads((ROOT/'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())['stats']['sources']['conditional']
            saved=Path(selected['source']);assert sha(saved)==selected['sha256']
            estimator=cpp('conditional','stats',saved)
        elif args.worker=='factorjoin':
            from factorjoin_stats import OriginalFactorJoin
            from native_duckdb.factorjoin_optimized import OptimizedBN
            artifact=HERE/'results/factorjoin_paper_pipeline_20261125/stats/artifact'
            model=artifact/'models/model_stats_greedy_100.pkl'
            assert sha(model)==manifest['model_hashes'][str(model)]
            estimator=OptimizedBN(OriginalFactorJoin(tables,domains,[],directory,dict(db=original),
                artifact=artifact,model_name='model_stats_greedy_100.pkl',
                implementation='Original STATS greedy100 BN, n_dim_dist=2, with query-local conditional/intermediate/parser reuse'))
            estimator.metrics.update(model_path=str(model),model_sha256=sha(model),
                variant='optimized_greedy100; historical 200-bin and older 100-bin results preserved separately')
        else:
            estimator=load('postgres',tables,domains,[],directory,dict(dataset='stats',db=None))
        result.update(metrics=estimator.metrics,native_engine=db.metadata,status='running')
        # Release the loader's dataframes before controls/timing. The executor
        # holds its own immutable copy and PG only needs tables during reload.
        del tables,domains
        segment=dict(number=len(result['segments']),started_utc=now())
        result['segments'].append(segment)
        result['active']=dict(phase='native_controls_before');save(path,result)
        segment['controls_before']=controls(db,compiled,queries);save(path,result)
        for index,query in enumerate(compiled):
            if STOP:break
            row=next((r for r in result['rows'] if r['index']==index),None)
            if row and (row.get('error') or (len(row['end_to_end'])==3)):
                continue
            if row is None:
                row=dict(index=index,sql=sql(query),truth=int(queries[index]['truth']),end_to_end=[],warmups=[])
                result['rows'].append(row)
            try:
                if hasattr(estimator,'set_query_sql'):
                    estimator.set_query_sql(queries[index]['sql'],len(query[0]))
                if args.worker=='factorjoin':
                    # Validate cache/parser optimizations against the identical
                    # immutable original model before this query's warmup.
                    from common import subset
                    from optimizer import connected
                    result['active']=dict(index=index,phase='original_factorjoin_subplan_parity');save(path,result)
                    supplied=native.estimates_for(query,estimator)
                    masks=sorted((m for m in range(1,1<<len(query[0])) if connected(query,m)),key=lambda m:(bin(m).count('1'),m))
                    for mask in masks:
                        key=tuple(sorted(query[0][j][0] for j in range(len(query[0])) if mask & (1<<j)))
                        reference=float(estimator.base.estimate(subset(query,mask)))
                        assert math.isfinite(reference) and reference>=0
                        assert math.isclose(supplied[key],reference,rel_tol=1e-10,abs_tol=1e-7),('Original FactorJoin parity mismatch',index,mask,supplied[key],reference)
                    row['original_factorjoin_parity']=dict(passed=True,subplans=len(masks),scope='Original same-model isolated-subplan API; query-local caches discarded; outside timing')
                    save(path,result)
                result['active']=dict(index=index,phase='untimed_query_warmup');save(path,result)
                profile_dir=directory/'warmup_profiles';profile_dir.mkdir(exist_ok=True)
                profile_path=profile_dir/f'query_{index:03d}_segment_{segment["number"]}.json'
                db.install({})
                db.query("SET profiling_output='"+str(profile_path)+"'; SET enable_profiling=json")
                try:
                    warmed=native.execute(original,query,estimator,row['truth'],60)
                finally:
                    db.install({});db.query('PRAGMA disable_profiling')
                from native_duckdb.audit_imdb_injection import profile_plan
                profiled=json.loads(profile_path.read_text())
                supplied={tuple(sorted(e['tables'])):e['estimate'] for e in warmed['injected_estimates']}
                executed=native.verify_plan(profile_plan(profiled),supplied)
                assert db.query("SELECT current_setting('enable_profiling')")[0][0] is None,'Timed profiling must remain off'
                row['warmups'].append(dict(segment=segment['number'],finished_utc=now(),execution_seconds=warmed['execution_seconds'],total_seconds=warmed['total_seconds'],truth_verified=True,
                    actual_profile=str(profile_path),profile_sha256=sha(profile_path),executed_physical_estimates_verified=len(executed)))
                save(path,result)
                for repeat in range(len(row['end_to_end']),3):
                    if STOP:break
                    result['active']=dict(index=index,phase='timed_repetition',repetition=repeat);save(path,result)
                    measured=native.execute(original,query,estimator,row['truth'],60)
                    measured.update(repetition=repeat,segment=segment['number'])
                    row['end_to_end'].append(measured);save(path,result)
            except Exception:
                row['error']=traceback.format_exc();save(path,result)
                if isinstance(sys.exc_info()[1],AssertionError):raise
                if 'Interrupted' not in row['error'] and 'interrupt' not in row['error']:raise
            print(args.worker,index,len(row['end_to_end']),flush=True)
        if not STOP:
            result['active']=dict(phase='native_controls_after');save(path,result)
            segment['controls_after']=controls(db,compiled,queries)
        segment['finished_utc']=now()
        result.update(status='checkpointed' if STOP else 'complete_with_explicit_coverage',active=None)
    except Exception:
        result.update(status='failed',error=traceback.format_exc());raise
    finally:
        if estimator and hasattr(estimator,'close'):estimator.close()
        if estimator:result['metrics']=estimator.metrics
        if db:db.close()
        if original:original.close()
        save(path,result)
    # Dedicated legacy workers may hang in extension teardown. All measured
    # work, state persistence, and connection/model closes precede this exit.
    sys.stdout.flush();sys.stderr.flush();os._exit(0 if result['status']!='failed' else 1)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--worker',choices=['conditional','factorjoin','postgres'])
    parser.add_argument('--resume',action='store_true')
    args=parser.parse_args();signal.signal(signal.SIGUSR1,request_stop)
    if args.worker:return worker(args)
    from native_duckdb.local_servers import server
    out=args.output.resolve();out.mkdir(exist_ok=True)
    file=out/'campaign.json'
    inputs={name:sha(HERE/name) for name in ('native_duckdb/warmed_stats_campaign.py','native_optimizer.py','native_duckdb/connection.py','native_duckdb/factorjoin_optimized.py','reproduction/factorjoin_stats.py','reproduction/factorjoin_progressive.py')}
    if file.exists():
        assert args.resume,'Existing campaign requires explicit --resume'
        manifest=json.loads(file.read_text());assert manifest['implementation_hashes']==inputs
    else:
        seed=20261127;order=['conditional','factorjoin','postgres'];random.Random(seed).shuffle(order)
        library=HERE/'native_duckdb/build/libduckdb.dylib'
        assert sha(library)==json.loads((library.parent/'build_manifest.json').read_text())['library_sha256']
        old=HERE/'results/native_duckdb_indexed_20261126/pk_fk/stats'
        audit=HERE/'results/duckdb_stats_injection_audit_20261127/validation.json'
        assert json.loads(audit.read_text())['status']=='passed'
        model=HERE/'results/factorjoin_paper_pipeline_20261125/stats/artifact/models/model_stats_greedy_100.pkl' 
        manifest=dict(status='waiting_for_exclusive_lock',created_utc=now(),seed=seed,method_order=order,implementation_hashes=inputs,
            historical_hashes={str(old/m/'result.json'):sha(old/m/'result.json') for m in order+['factorjoin_stats100']},
            model_hashes={str(model):sha(model)},prior_injection_audit=dict(path=str(audit),sha256=sha(audit)),
            configuration=dict(dataset='stats',index_mode='pk_fk',library=str(library),library_sha256=sha(library),
                execution_repeats=3,warmups_per_query_per_segment=1,query_timeout_seconds=60,threads=1,memory_limit='8GB',
                protocol='stats_method_blocks_seeded_order_query_warmups_native_anchors_v1',anchor_queries=list(ANCHORS),anchor_repeats=3,factorjoin_variant='optimized_original_greedy100_BN_2D_query_local_reuse'))
    manifest.update(dispatcher_pid=os.getpid(),resume_command='PYTHONPYCACHEPREFIX=/tmp/cardest-pycache '+str(Path(sys.executable).absolute())+' '+str(Path(__file__).resolve())+' --output '+str(out)+' --resume')
    save(file,manifest);refresh(out,manifest)
    wake=None
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
        manifest.update(status='running',caffeinate_pid=wake.pid);save(file,manifest)
        checkpointed=False
        try:
            for method in manifest['method_order']:
                resultfile=out/method/'result.json'
                if resultfile.exists() and json.loads(resultfile.read_text())['status']=='complete_with_explicit_coverage':continue
                if STOP:break
                manifest['active_method']=method;save(file,manifest);refresh(out,manifest)
                with server(method,out/(method+'_estimator_server.log')):
                    with (out/(method+'_worker.log')).open('a') as log:
                        child=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--output',str(out),'--worker',method],stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,PYTHONHASHSEED='0'))
                        manifest['worker_pid']=child.pid;save(file,manifest)
                        signaled=False
                        while child.poll() is None:
                            if STOP and not signaled:
                                child.send_signal(signal.SIGUSR1);signaled=True
                            manifest['heartbeat_utc']=now();save(file,manifest);refresh(out,manifest);time.sleep(3)
                        refresh(out,manifest)
                        if child.returncode:raise RuntimeError(f'{method} worker failed: {child.returncode}; see worker log')
                        if json.loads(resultfile.read_text())['status']=='checkpointed':
                            checkpointed=True;break
            manifest.update(status='checkpointed' if STOP or checkpointed else 'complete',active_method=None,worker_pid=None)
        except Exception:
            manifest.update(status='failed',error=traceback.format_exc());raise
        finally:
            if wake:wake.terminate()
            assert all(sha(p)==h for p,h in manifest['historical_hashes'].items())
            assert all(sha(p)==h for p,h in manifest['model_hashes'].items())
            manifest['historical_results_unchanged']=True;save(file,manifest);refresh(out,manifest)


if __name__=='__main__':main()
