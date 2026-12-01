"""STATS-CEB: saved-map, prepared-plan and all-query executed-profile audit.

No estimator training or fresh E2E measurements. Immutable maps are replayed.
Trap values installed after prepare expose any unexpected late CE reads.
"""
import argparse
from collections import Counter
from datetime import datetime,timezone
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import traceback

ROOT=Path(__file__).resolve().parents[2];HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
from native_duckdb.audit_imdb_injection import estimates,profile_plan
from native_duckdb.indexed_executor import definitions,build_indexes
from native_optimizer import verify_plan,verify_injection_trace


def now():return datetime.now(timezone.utc).isoformat()
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def empty(nodes):return any(n['name'].strip()=='EMPTY_RESULT' or empty(n.get('children',[])) for n in nodes)
def save(p,d):
    t=p.with_suffix('.tmp');t.write_text(json.dumps(d,indent=2,allow_nan=False)+'\n');t.replace(p)


def publish(out,state):
    state['updated_utc']=now();save(out/'audit.json',state)
    lines=['# STATS-CEB DuckDB cardinality-injection audit','',
        f"Status: **{state['status']}**. Updated: {state['updated_utc']}",f"Active: {state.get('active')}",'',
        'Pinned DuckDB 1.4.5 optimizer and executor, one thread, 8 GB; fixed saved maps. No new estimator training or online E2E timing claims. Existing results are read-only.','',
        '## Saved-evidence checks','',
        '| Index mode | Method | Successful records checked | Estimate reads checked | Physical estimates checked | Unverifiable legacy records | Failed attempts retained |',
        '|---|---|---:|---:|---:|---:|---:|']
    for k,r in state.get('saved_audits',{}).items():
        mode,method=k.split(':');lines.append(f"| {mode} | {method} | {r['successful_records_checked']} | {r['estimate_reads_checked']} | {r['physical_estimates_checked']} | {r['unverifiable_legacy_records']} | {r['failed_attempts']} |")
    lines+=['','## Live prepared-plan checks','',
        '| Index mode | Method | Queries checked | Estimate reads checked | Physical estimates checked |',
        '|---|---|---:|---:|---:|']
    for k,r in state.get('prepared_audits',{}).items():
        mode,method=k.split(':');lines.append(f"| {mode} | {method} | {r['queries']} / 146 | {r['estimate_reads_checked']} | {r['physical_estimates_checked']} |")
    lines+=['','## Executed profiles with PK+FK','',
        '| Estimator | Profiles and exact COUNT checks | Late reads of trap estimates |',
        '|---|---:|---:|']
    for method in ('conditional','postgres'):
        records=state.get('executed_profiles',{}).get(method,[])
        lines.append(f"| {method} | {len(records)} / 146 | {sum(r['late_estimate_reads'] for r in records)} |")
    lines+=['','After each prepare, the original map is replaced with 1-row trap estimates. Execution must consume none of them, return the exact SQL truth, and retain the original supplied scan/join estimates in its actual profile. Missing-map, stale-context and estimate-delivery faults stop the audit. Profile timings are diagnostic and do not replace benchmark latencies.','',
        '[Raw audit](audit.json) · [Preserved STATS PK+FK report](../native_duckdb_indexed_20261126/pk_fk/report.md)','']
    t=out/'progress.md.tmp';t.write_text('\n'.join(lines));t.replace(out/'progress.md')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    out=a.output.resolve();out.mkdir(exist_ok=False);(out/'profiles').mkdir()
    comparison=json.loads((HERE/'results/native_duckdb_indexed_20261126/comparison.json').read_text())
    cases=[r for r in comparison['rows'] if r['dataset']=='stats']
    state=dict(status='waiting_for_exclusive_lock',created_utc=now(),dispatcher_pid=os.getpid(),
        dataset='stats',saved_audits={},prepared_audits={},executed_profiles={},historical_hashes={},
        protocol='Read-only saved evidence for all available STATS methods/designs; live CC/PG 146-query prepare checks for none/PK/PK+FK; actual execution/profile and trap-map test for all CC/PG queries with PK+FK')
    publish(out,state)
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())]);state['caffeinate_pid']=wake.pid
        db=original=None
        try:
            state['status']='checking_saved_evidence';publish(out,state)
            selected={}
            for case in cases:
                path=Path(case['result']);state['historical_hashes'][str(path)]=sha(path)
                d=json.loads(path.read_text());key=case['index_mode']+':'+case['method']
                stats=dict(result=str(path),queries=len(d['rows']),successful_records_checked=0,estimate_reads_checked=0,physical_estimates_checked=0,unverifiable_legacy_records=0,failed_attempts=0)
                for row in d['rows']:
                    for e in row.get('end_to_end',[]):
                        if e['status']!='ok':stats['failed_attempts']+=1;continue
                        if 'native_injection_trace' not in e or 'physical_plan' not in e or 'injected_estimates' not in e:
                            stats['unverifiable_legacy_records']+=1;continue
                        supplied=estimates(e)
                        stats['estimate_reads_checked']+=verify_injection_trace(e['native_injection_trace'],supplied,allow_empty=empty(e['physical_plan']))
                        stats['physical_estimates_checked']+=len(verify_plan(e['physical_plan'],supplied))
                        if 'result_count' in e:assert int(e['result_count'])==int(row['truth'])
                        stats['successful_records_checked']+=1
                state['saved_audits'][key]=stats
                if case['method'] in ('conditional','postgres'):
                    selected[key]={r['index']:r for r in d['rows']}
                    assert len(selected[key])==146
                publish(out,state)
            from common import full,sql
            import duckdb
            import native_optimizer as native
            library=HERE/'native_duckdb/build/libduckdb.dylib'
            assert sha(library)==json.loads((library.parent/'build_manifest.json').read_text())['library_sha256']
            os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']=str(library)
            state.update(status='loading_exact_stats_source',library_sha256=sha(library));publish(out,state)
            tables,domains,queries,compiled,*_=full.bench.study.load('stats')
            original=duckdb.connect();original.execute('SET threads=1');original.execute("SET memory_limit='8GB'")
            for table,frame in tables.items():
                original.register('input_frame',frame);original.execute(f'CREATE TABLE "{table}" AS SELECT * FROM input_frame');original.unregister('input_frame')
            original.execute('ANALYZE')
            db=native.connection(original);db.query('PRAGMA disable_profiling')
            state['engine']=db.metadata
            state['source_schemas']={table:db.query(f'DESCRIBE "{table}"') for table in tables}
            for key,rows in selected.items():
                for i,row in rows.items():assert (row['sql'],int(row['truth']))==(sql(compiled[i]),int(queries[i]['truth'])),('Workload identity changed',key,i)
            state['loaded_workload_identity_verified']=True
            del tables,domains
            for mode in ('none','pk','pk_fk'):
                db.install({})
                for index in definitions('stats','pk_fk'):db.query('DROP INDEX IF EXISTS "'+index['name']+'"')
                state.setdefault('index_treatments',{})[mode]=build_indexes(db,'stats',mode)
                control=json.loads(db.query('EXPLAIN (FORMAT JSON) '+sql(compiled[37]))[0][1])
                for method in ('conditional','postgres'):
                    key=mode+':'+method
                    proof=dict(queries=0,estimate_reads_checked=0,physical_estimates_checked=0,trace_file=str(out/(mode+'_'+method+'_prepare.jsonl.gz')))
                    state['prepared_audits'][key]=proof
                    with gzip.open(proof['trace_file'],'wt') as stream:
                        for i,row in selected[key].items():
                            state.update(status='checking_live_prepared_plans',active=dict(index_mode=mode,method=method,query=i))
                            supplied=estimates(next(t for t in row['end_to_end'] if t['status']=='ok'))
                            db.install(supplied);db.query('PREPARE cardest_stats_audit AS '+row['sql']);trace=db.trace();db.install({})
                            physical=json.loads(db.query('EXPLAIN (FORMAT JSON) EXECUTE cardest_stats_audit')[0][1])
                            assert not db.trace(),'Prepared EXPLAIN performed new external estimation'
                            proof['estimate_reads_checked']+=verify_injection_trace(trace,supplied,allow_empty=empty(physical))
                            proof['physical_estimates_checked']+=len(verify_plan(physical,supplied));proof['queries']+=1
                            stream.write(json.dumps(dict(index=i,supplied=[dict(tables=k,estimate=v) for k,v in supplied.items()],trace=trace,physical_plan=physical))+'\n')
                            db.query('DEALLOCATE cardest_stats_audit')
                            if i%10==0:publish(out,state)
                    publish(out,state)
                db.install({});after=json.loads(db.query('EXPLAIN (FORMAT JSON) '+sql(compiled[37]))[0][1])
                assert control==after,'Clearing injection failed to restore native control'
                state.setdefault('native_controls_restored',{})[mode]=True;publish(out,state)
            # Last treatment remains PK+FK. Profile every query exactly once
            # per estimator, with deliberately invalid post-prepare CE maps.
            state['executed_profiles']={m:[] for m in ('conditional','postgres')}
            for i in range(146):
                order=('conditional','postgres') if i%2==0 else ('postgres','conditional')
                for method in order:
                    state.update(status='checking_all_executed_plans',active=dict(query=i,method=method));publish(out,state)
                    row=selected['pk_fk:'+method][i];supplied=estimates(next(t for t in row['end_to_end'] if t['status']=='ok'))
                    target=out/'profiles'/f'query_{i:03d}_{method}.json'
                    db.install({});db.query("SET profiling_output='"+str(target)+"'; SET enable_profiling=json")
                    db.install(supplied);prepared=db.prepare(row['sql']);prepare_trace=db.trace()
                    # A nonempty trap map ensures any late lookup is traced,
                    # unlike simply clearing the map (which disables the hook).
                    db.install({key:1.0 for key in supplied})
                    timer=threading.Timer(90,db.interrupt);timer.start();started=time.perf_counter()
                    try:count=int(db.execute_prepared(prepared)[0][0])
                    finally:
                        elapsed=time.perf_counter()-started;timer.cancel();timer.join();db.destroy_prepared(prepared)
                    late=db.trace();db.install({});db.query('PRAGMA disable_profiling')
                    assert count==int(row['truth']),('Executed COUNT mismatch',i,method,count,row['truth'])
                    assert not late,('Late optimizer read of trap estimates',i,method,late[:5])
                    profile=json.loads(target.read_text());physical=profile_plan(profile)
                    reads=verify_injection_trace(prepare_trace,supplied,allow_empty=empty(physical))
                    checked=verify_plan(physical,supplied)
                    state['executed_profiles'][method].append(dict(index=i,result_count=count,truth_verified=True,
                        prepare_estimate_reads_checked=reads,physical_estimates_checked=len(checked),late_estimate_reads=0,
                        diagnostic_profile_seconds=elapsed,profile=str(target),
                        estimate_retention_with_post_prepare_trap=True))
                    publish(out,state)
                    print('stats',method,i,'verified',flush=True)
            state.update(status='complete',active=None,finished_utc=now())
        except Exception:
            state.update(status='failed',error=traceback.format_exc());raise
        finally:
            if db:db.close()
            if original:original.close()
            wake.terminate()
            assert all(sha(p)==h for p,h in state['historical_hashes'].items())
            state['historical_results_unchanged']=True;publish(out,state)


if __name__=='__main__':main()
