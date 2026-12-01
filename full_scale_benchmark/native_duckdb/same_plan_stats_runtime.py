"""Balanced execution-only STATS replay for CC/FactorJoin same-plan gaps."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
from native_duckdb.connection import Connection
from native_duckdb.indexed_executor import build_indexes
from native_duckdb.audit_imdb_injection import estimates,profile_plan
from native_optimizer import verify_plan,verify_injection_trace


def now():return datetime.now(timezone.utc).isoformat()
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,d):
    t=p.with_suffix('.tmp');t.write_text(json.dumps(d,indent=2,allow_nan=False)+'\n');t.replace(p)


def normalize(nodes,actual=False):
    answer=[]
    for n in nodes:
        record=dict(name=n.get('name',n.get('operator_name','')).strip(),
                    extra_info={k:v for k,v in n.get('extra_info',{}).items() if k!='Estimated Cardinality'},
                    children=normalize(n.get('children',[]),actual))
        if actual:
            record.update(actual_rows=n.get('operator_cardinality'),rows_scanned=n.get('operator_rows_scanned'))
        answer.append(record)
    return answer


def summary(state):
    result={}
    for key,query in state.get('queries',{}).items():
        rows=query.get('pairs',[])
        if not rows:continue
        ratios=[p['conditional']['execution_seconds']/p['factorjoin']['execution_seconds'] for p in rows]
        logs=list(map(math.log,ratios));geo=math.exp(statistics.mean(logs))
        # Descriptive interval only: six adjacent pairs are a small sample and
        # cannot establish absence of all temporal dependence.
        if len(rows)==6:
            half=2.5705818366*statistics.stdev(logs)/math.sqrt(6)
            interval=[math.exp(statistics.mean(logs)-half),math.exp(statistics.mean(logs)+half)]
        else:interval=None
        first_ratios=[p[p['order'][0]]['execution_seconds']/p[p['order'][1]]['execution_seconds'] for p in rows]
        result[key]=dict(pairs=len(rows),cc_median_seconds=statistics.median(p['conditional']['execution_seconds'] for p in rows),
            factorjoin_median_seconds=statistics.median(p['factorjoin']['execution_seconds'] for p in rows),
            cc_over_factorjoin_paired_geomean=geo,paired_ratio_approx_t95_interval=interval,
            first_over_second_geomean=math.exp(statistics.mean(map(math.log,first_ratios))),
            pair_ratios=ratios,factorjoin_faster_pairs=sum(r>1 for r in ratios),
            cc_first_ratios=[r for r,p in zip(ratios,rows) if p['order'][0]=='conditional'],
            factorjoin_first_ratios=[r for r,p in zip(ratios,rows) if p['order'][0]=='factorjoin'])
    return result


def publish(out,state):
    state['updated_utc']=now();state['summary']=summary(state);save(out/'diagnostic.json',state)
    lines=['# DuckDB same-plan runtime diagnostic','',f"Status: **{state['status']}**. Updated: {state['updated_utc']}",f"Active: {state.get('active')}",'',
        'PK+FK; STATS-CEB; original DuckDB 1.4.5 binary; one thread; 8 GB. Fixed saved CC/FactorJoin estimate maps are replayed to isolate plan/execution effects. These are not new online E2E measurements. One warmup per query/method, two paired rounds, CC-first and FactorJoin-first alternating. Profiling/logging run separately from timing. The map is cleared after each prepare; runtime hook reads are checked absent.', '',
        '| Query | Pairs | CC median execution (s) | FactorJoin-estimate median (s) | Paired CC/PG geomean | Approx. paired 95% interval | First/second geomean |',
        '|---:|---:|---:|---:|---:|---|---:|']
    for key,r in state['summary'].items():
        ci=r['paired_ratio_approx_t95_interval'];interval=f'{ci[0]:.4f}–{ci[1]:.4f}' if ci else 'pending'
        lines.append(f"| {key} | {r['pairs']}/2 | {r['cc_median_seconds']:.4f} | {r['factorjoin_median_seconds']:.4f} | {r['cc_over_factorjoin_paired_geomean']:.4f} | {interval} | {r['first_over_second_geomean']:.4f} |")
    lines+=['','CC/PG >1 means FactorJoin estimates execute faster. First/second is a position diagnostic balanced across estimator labels. The approximate t intervals describe this small set of paired log-ratios; they do not account for every possible temporal dependence.','',
        '## Runtime evidence','']
    for key,q in state.get('queries',{}).items():
        evidence=q.get('runtime_comparison')
        if evidence:lines.append(f"- Query {key}: {json.dumps(evidence,sort_keys=True)}")
    lines+=['','[Raw diagnostic](diagnostic.json) · [Preserved full warmed benchmark](../native_duckdb_stats_pkfk_warmed_20261127/progress.md)','']
    temp=out/'progress.md.tmp';temp.write_text('\n'.join(lines));temp.replace(out/'progress.md')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    out=args.output.resolve();out.mkdir(exist_ok=True)
    assert not (out/'diagnostic.json').exists(), 'Refuse to replace diagnostic observations'
    source=HERE/'results/native_duckdb_stats_pkfk_warmed_20261127'
    files={m:source/m/'result.json' for m in ('conditional','factorjoin')}
    data={m:{r['index']:r for r in json.loads(f.read_text())['rows']} for m,f in files.items()}
    state=dict(status='waiting_for_exclusive_lock',created_utc=now(),dispatcher_pid=os.getpid(),query_order=[119,121,125],queries={},
        historical_hashes={str(f):sha(f) for f in files.values()},
        protocol='Execution-only diagnostic; saved immutable maps, balanced adjacent pairs; separate profiles and PhysicalOperator logs; no FactorJoin server or estimator inference',
        source_archive_sha256='29931ac91cf9077292773099a900c67be6d13b933978e176249b6e5b75b0b958')
    publish(out,state)
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())]);state['caffeinate_pid']=wake.pid
        db=None
        try:
            library=HERE/'native_duckdb/build/libduckdb.dylib'
            assert sha(library)==json.loads((library.parent/'build_manifest.json').read_text())['library_sha256']
            state.update(status='loading',library_sha256=sha(library));publish(out,state)
            import duckdb
            from common import full
            import native_optimizer as native
            tables,domains,queries,compiled,*_=full.bench.study.load('stats')
            original=duckdb.connect()
            original.execute("SET threads=1; SET memory_limit='8GB'")
            for table,frame in tables.items():
                original.register('input_frame',frame)
                original.execute(f'CREATE TABLE "{table}" AS SELECT * FROM input_frame')
                original.unregister('input_frame')
            original.execute('ANALYZE')
            os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']=str(library)
            db=native.connection(original)
            db.query('PRAGMA disable_profiling; SET enable_logging=false')
            state['index_treatment']=build_indexes(db,'stats','pk_fk')
            state['settings']=db.query('SELECT name,value FROM duckdb_settings() ORDER BY name')
            state['schemas']={t:db.query(f'DESCRIBE "{t}"') for t in tables}
            def execute(row,supplied):
                db.install(supplied);prepared=db.prepare(row['sql']);trace=db.trace();verify_injection_trace(trace,supplied)
                db.install({})
                timer=threading.Timer(90,db.interrupt);timer.start();started=time.perf_counter()
                try:count=int(db.execute_prepared(prepared)[0][0])
                finally:
                    elapsed=time.perf_counter()-started;timer.cancel();timer.join();db.destroy_prepared(prepared)
                assert count==row['truth'];assert not db.trace(),'Prepared execution performed new cardinality lookups'
                return dict(execution_seconds=elapsed,result_count=count,truth_verified=True,runtime_injection_reads=0,
                            prepare_estimate_reads=len(trace),finished_utc=now())
            for index in state['query_order']:
                rows={m:data[m][index] for m in data};maps={m:estimates(rows[m]['end_to_end'][0]) for m in rows}
                assert rows['conditional']['sql']==rows['factorjoin']['sql']
                assert normalize(rows['conditional']['end_to_end'][0]['physical_plan'])==normalize(rows['factorjoin']['end_to_end'][0]['physical_plan'])
                q=dict(sql=rows['conditional']['sql'],truth=rows['conditional']['truth'],warmups={},pairs=[],profiles={})
                state['queries'][str(index)]=q
                for m in ('conditional','factorjoin'):
                    state.update(status='warming_up',active=dict(query=index,method=m));publish(out,state)
                    q['warmups'][m]=execute(rows[m],maps[m]);publish(out,state)
                for repeat in range(2):
                    order=['conditional','factorjoin'] if repeat%2==0 else ['factorjoin','conditional']
                    pair=dict(round=repeat,order=order)
                    for m in order:
                        state.update(status='timing_balanced_pairs',active=dict(query=index,round=repeat,method=m));publish(out,state)
                        pair[m]=execute(rows[m],maps[m])
                        # Persist the first half too, so a long query never
                        # discards a completed observation on interruption.
                        q['active_pair']=pair;publish(out,state)
                    q['pairs'].append(pair);q.pop('active_pair',None);publish(out,state)
                for m in ('conditional','factorjoin'):
                    state.update(status='profiling_and_logging',active=dict(query=index,method=m));publish(out,state)
                    target=out/f'query_{index}_{m}_profile.json'
                    db.query("CALL truncate_duckdb_logs(); SET enabled_log_types='PhysicalOperator'; SET logging_level=debug; SET enable_logging=true")
                    db.query("SET profiling_output='"+str(target)+"'; SET enable_profiling=json")
                    receipt=execute(rows[m],maps[m]);profile=json.loads(target.read_text())
                    verify_plan(profile_plan(profile),maps[m])
                    db.query('PRAGMA disable_profiling; SET enable_logging=false')
                    logs=[message for (message,) in db.query("SELECT message FROM duckdb_logs() WHERE type='PhysicalOperator' ORDER BY timestamp")]
                    q['profiles'][m]=dict(path=str(target),receipt=receipt,physical_operator_logs=logs,
                        actual_operator_signature=normalize(profile.get('children',[]),actual=True),
                        peak_temp_dir_bytes=profile['system_peak_temp_dir_size'],
                        cumulative_peak_buffer_bytes=profile['system_peak_buffer_memory'],
                        peak_memory_note='Process-lifetime high-water mark; use per-join Build size logs for paired memory comparison')
                    save(out/f'query_{index}_{m}_runtime_log.json',dict(messages=logs))
                    publish(out,state)
                a=q['profiles']['conditional'];b=q['profiles']['factorjoin']
                scrub=lambda logs:Counter(re.sub(r',? __estimated_cardinality__=[0-9]+','',line) for line in logs)
                ca,cb=scrub(a['physical_operator_logs']),scrub(b['physical_operator_logs'])
                q['runtime_comparison']=dict(actual_operator_rows_scans_filters_and_projections_equal=a['actual_operator_signature']==b['actual_operator_signature'],
                    physical_operator_logs_equal_except_estimates=ca==cb,
                    cc_only_logs=list((ca-cb).elements()),factorjoin_only_logs=list((cb-ca).elements()),
                    external_hash_join_flags={m:[line for line in q['profiles'][m]['physical_operator_logs'] if "'event': Finalize" in line] for m in rows},
                    temp_spill_bytes={m:q['profiles'][m]['peak_temp_dir_bytes'] for m in rows})
                publish(out,state)
            state.update(status='complete',active=None,finished_utc=now())
        except Exception:
            import traceback
            state.update(status='failed',error=traceback.format_exc());raise
        finally:
            if db:db.close()
            if 'original' in locals():original.close()
            wake.terminate();assert all(sha(p)==h for p,h in state['historical_hashes'].items())
            state['historical_results_unchanged']=True;publish(out,state)


if __name__=='__main__':main()
