"""Saved-evidence and executed-prepared-plan audit on full IMDb/JOB-light.

Estimate replays here are diagnostic, not fresh online-estimation benchmarks.
Historical artifacts are read-only. No PostgreSQL service is started.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT/'full_scale_benchmark'
sys.path[:0] = [str(HERE), str(HERE/'reproduction')]
from native_duckdb.connection import Connection
from native_duckdb.indexed_executor import build_indexes, definitions
from native_optimizer import verify_plan


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2)+'\n')
    temporary.replace(path)


def estimates(item):
    return {tuple(sorted(x['tables'])):float(x['estimate']) for x in item['injected_estimates']}


def verify_trace(trace, supplied):
    if supplied and not trace:
        raise AssertionError('No supplied cardinalities consumed')
    for event in trace:
        key=tuple(sorted(event['tables']))
        assert key in supplied,('Unexpected subset',key)
        assert event['estimate']==supplied[key],('Consumed value mismatch',key,event['estimate'],supplied[key])
    return len(trace)


def signature(node):
    info=node.get('extra_info',{})
    return info.get('Table') or (node['name'].strip()+'('+','.join(signature(c) for c in node.get('children',[]))+')')


def profile_plan(profile):
    return [dict(name=n['operator_name'],extra_info=n['extra_info'],children=profile_plan(n)) for n in profile.get('children',[])]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    out=args.output.resolve();out.mkdir(exist_ok=True)
    base=HERE/'results/native_duckdb_indexed_20261126'
    comparison=json.loads((base/'comparison.json').read_text())
    state=dict(status='auditing_saved_evidence',started_utc=datetime.now(timezone.utc).isoformat(),
        dispatcher_pid=os.getpid(),methods=['conditional','postgres'],dataset='imdb_full',
        dataset_scope='70 JOB-light queries on the full six-table IMDb numeric projection; not full JOB',
        protocol='Historical estimate replay; all-plan validation plus independent unprofiled prepared execution and instrumented execution. No new E2E claim.',
        historical_hashes={},cohorts={},live_validation={},timings={},profiles={})
    data={}
    for mode in ('none','pk','pk_fk'):
        pair={}
        for method in ('conditional','postgres'):
            source=Path(next(r['result'] for r in comparison['rows'] if (r['index_mode'],r['dataset'],r['method'])==(mode,'imdb_full',method)))
            state['historical_hashes'][str(source)]=sha(source)
            d=json.loads(source.read_text());pair[method]={r['index']:r for r in d['rows']}
            events=checked=truth_flags=0
            for row in d['rows']:
                for item in row['end_to_end']:
                    if item['status']!='ok':continue
                    supplied=estimates(item)
                    events+=verify_trace(item['native_injection_trace'],supplied)
                    checked+=len(verify_plan(item['physical_plan'],supplied))
                    if item.get('truth_verified'):truth_flags+=1
                    if item.get('result_count') is not None:assert int(item['result_count'])==int(row['truth'])
            state['cohorts'][mode+':'+method]=dict(source=str(source),queries=len(d['rows']),
                consumed_estimates_checked=events,physical_estimates_checked=checked,explicit_truth_verified_repetitions=truth_flags,
                successful_repetitions=sum(t['status']=='ok' for r in d['rows'] for t in r['end_to_end']))
        for i in pair['conditional']:
            assert (pair['conditional'][i]['sql'],pair['conditional'][i]['truth'])==(pair['postgres'][i]['sql'],pair['postgres'][i]['truth'])
        data[mode]=pair
        values={m:{i:statistics.median(t['total_seconds'] for t in r['end_to_end']) for i,r in pair[m].items() if len(r['end_to_end'])==3 and all(t['status']=='ok' for t in r['end_to_end'])} for m in pair}
        matched=sorted(values['conditional'].keys() & values['postgres'].keys())
        stats=dict(matched_queries=len(matched),cc_total_seconds=sum(values['conditional'][i] for i in matched),postgres_total_seconds=sum(values['postgres'][i] for i in matched))
        stats['cc_over_postgres']=stats['cc_total_seconds']/stats['postgres_total_seconds']
        gaps=sorted([(i,values['conditional'][i]-values['postgres'][i]) for i in matched],key=lambda a:a[1],reverse=True)
        same=[]
        for i in matched:
            if signature(pair['conditional'][i]['end_to_end'][0]['physical_plan'][0])==signature(pair['postgres'][i]['end_to_end'][0]['physical_plan'][0]):same.append(i)
        stats.update(largest_postgres_advantages=gaps[:10],same_order_and_build_side_queries=same)
        state.setdefault('historical_comparisons',{})[mode]=stats
    save(out/'audit.json',state)
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
        state['caffeinate_pid']=wake.pid
        db=None
        try:
            library=HERE/'native_duckdb/build/libduckdb.dylib'
            assert sha(library)==json.loads((library.parent/'build_manifest.json').read_text())['library_sha256']
            db=Connection(library)
            db.query("SET threads=1; SET memory_limit='8GB'; SET disabled_optimizers=''")
            state.update(status='loading_exact_saved_imdb_projection',library_sha256=sha(library))
            save(out/'audit.json',state)
            source=ROOT/'imdb_full_study/data/imdb_full.duckdb'
            db.query("ATTACH '"+str(source)+"' AS source (READ_ONLY)")
            tables=['cast_info','movie_companies','movie_info','movie_info_idx','movie_keyword','title']
            for table in tables:
                db.query(f'CREATE TABLE "{table}" AS SELECT * FROM source."{table}"')
            db.query('DETACH source');db.query('ANALYZE')
            state['tables']={t:dict(rows=int(db.query(f'SELECT count(*) FROM "{t}"')[0][0]),schema=db.query(f'DESCRIBE "{t}"')) for t in tables}
            for mode in ('none','pk','pk_fk'):
                if mode!='none':
                    for item in definitions('imdb_full','pk_fk'):
                        db.query('DROP INDEX IF EXISTS "'+item['name']+'"')
                state.update(status='validating_prepared_plans',active=dict(index_mode=mode))
                state.setdefault('index_treatments',{})[mode]=build_indexes(db,'imdb_full',mode)
                save(out/'audit.json',state)
                for method in ('conditional','postgres'):
                    count=reads=operators=0
                    for i,row in data[mode][method].items():
                        supplied=estimates(row['end_to_end'][0])
                        db.install(supplied)
                        db.query('PREPARE cardest_audit AS '+row['sql'])
                        trace=db.trace()
                        reads+=verify_trace(trace,supplied)
                        # Inspect the already prepared statement itself, not a
                        # separately optimized EXPLAIN of the raw query.
                        db.install({})
                        plan=json.loads(db.query('EXPLAIN (FORMAT JSON) EXECUTE cardest_audit')[0][1])
                        operators+=len(verify_plan(plan,supplied))
                        assert not db.trace(),'EXPLAIN EXECUTE unexpectedly replanned after clearing map'
                        db.query('DEALLOCATE cardest_audit')
                        count+=1
                    state['live_validation'][mode+':'+method]=dict(prepared_queries=count,consumed_estimates_verified=reads,physical_estimates_verified=operators,prepared_plan_persists_after_map_cleared=True)
                    save(out/'audit.json',state)
            # Focused, interleaved replay on the largest real plan-shape
            # difference (49) and the largest aggregate timing contributor
            # with the same shape (59). Replay is not online model inference.
            for i in (49,59):
                methods=('conditional','postgres')
                for repetition in range(-1,3):
                    for method in methods if repetition%2 else tuple(reversed(methods)):
                        row=data['pk_fk'][method][i];supplied=estimates(row['end_to_end'][0])
                        state.update(status='running_interleaved_replay',active=dict(query=i,method=method,repetition=repetition))
                        save(out/'audit.json',state)
                        db.install(supplied)
                        prepared=db.prepare(row['sql']);verify_trace(db.trace(),supplied)
                        started=time.perf_counter()
                        try:result=int(db.execute_prepared(prepared)[0][0])
                        finally:db.destroy_prepared(prepared)
                        elapsed=time.perf_counter()-started;db.install({})
                        assert result==row['truth']
                        if repetition>=0:
                            state['timings'].setdefault(str(i)+':'+method,[]).append(dict(execution_seconds=elapsed,result_count=result,truth_verified=True,repetition=repetition))
                            save(out/'audit.json',state)
                for method in methods:
                    row=data['pk_fk'][method][i];supplied=estimates(row['end_to_end'][0])
                    target=out/f'query_{i}_{method}_profile.json'
                    db.query("SET profiling_output='"+str(target)+"'; SET enable_profiling=json")
                    db.install(supplied)
                    prepared=db.prepare(row['sql'])
                    try:result=int(db.execute_prepared(prepared)[0][0])
                    finally:db.destroy_prepared(prepared)
                    assert result==row['truth']
                    profile=json.loads(target.read_text())
                    plan=profile_plan(profile)
                    checked=verify_plan(plan,supplied)
                    state['profiles'][str(i)+':'+method]=dict(path=str(target),actual_executed_estimates_verified=len(checked),truth_verified=True)
                    db.install({});db.query('PRAGMA disable_profiling')
                    save(out/'audit.json',state)
            state.update(status='complete',active=None,finished_utc=datetime.now(timezone.utc).isoformat())
        finally:
            if db:db.close()
            wake.terminate()
            assert all(sha(p)==h for p,h in state['historical_hashes'].items())
            state['historical_results_unchanged']=True
            save(out/'audit.json',state)


if __name__=='__main__':main()
