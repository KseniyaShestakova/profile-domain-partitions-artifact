"""A/B timing noise control: both labels execute the exact same prepared handle."""
import argparse
from datetime import datetime,timezone
import fcntl
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2];HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
from native_duckdb.connection import Connection
from native_duckdb.indexed_executor import build_indexes
from native_duckdb.audit_imdb_injection import estimates
from native_optimizer import verify_injection_trace


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    out=args.output.resolve();state=dict(status='waiting_for_lock',created_utc=datetime.now(timezone.utc).isoformat(),
        protocol='Noise control: A and B are arbitrary labels; both use one CC-map-prepared handle per query, same DuckDB connection, no reprepare or estimate change.',queries={})
    def save():
        p=out/'placebo.json';t=p.with_suffix('.tmp');t.write_text(json.dumps(state,indent=2)+'\n');t.replace(p)
    save()
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())]);db=None
        try:
            state['status']='loading';save()
            db=Connection(HERE/'native_duckdb/build/libduckdb.dylib')
            db.query("SET threads=1;SET memory_limit='8GB';SET disabled_optimizers=''; PRAGMA disable_profiling; SET enable_logging=false")
            db.query("ATTACH '"+str(ROOT/'imdb_full_study/data/imdb_full.duckdb')+"' AS source (READ_ONLY)")
            for t in ('title','cast_info','movie_companies','movie_info','movie_info_idx','movie_keyword'):
                db.query(f'CREATE TABLE "{t}" AS SELECT * FROM source."{t}"')
            db.query('DETACH source; ANALYZE');build_indexes(db,'imdb_full','pk_fk')
            data=json.loads((HERE/'results/native_duckdb_imdb_pkfk_warmed_20261127/conditional/result.json').read_text())
            for index in (60,50):
                row=next(r for r in data['rows'] if r['index']==index);supplied=estimates(row['end_to_end'][0]);db.install(supplied)
                prepared=db.prepare(row['sql']);verify_injection_trace(db.trace(),supplied);db.install({})
                q=dict(pairs=[],prepared_handle_reused=True,source_estimator='conditional',truth=row['truth']);state['queries'][str(index)]=q
                def execute():
                    start=time.perf_counter();count=int(db.execute_prepared(prepared)[0][0]);elapsed=time.perf_counter()-start
                    assert count==row['truth'] and not db.trace();return elapsed
                try:
                    execute();execute()
                    for repeat in range(6):
                        order=['A','B'] if repeat%2==0 else ['B','A'];pair=dict(round=repeat,order=order)
                        for label in order:
                            state.update(status='timing_same_handle',active=dict(query=index,round=repeat,label=label));save();pair[label]=execute()
                        q['pairs'].append(pair);save()
                finally:db.destroy_prepared(prepared)
                ratios=[p['A']/p['B'] for p in q['pairs']];logs=list(map(math.log,ratios));half=2.5705818366*statistics.stdev(logs)/math.sqrt(6)
                q['summary']=dict(A_median=statistics.median(p['A'] for p in q['pairs']),B_median=statistics.median(p['B'] for p in q['pairs']),
                    paired_geomean=math.exp(statistics.mean(logs)),paired_t95=[math.exp(statistics.mean(logs)-half),math.exp(statistics.mean(logs)+half)],
                    min_pair_ratio=min(ratios),max_pair_ratio=max(ratios),pair_ratios=ratios)
                save()
            state.update(status='complete',active=None,finished_utc=datetime.now(timezone.utc).isoformat())
        finally:
            if db:db.close()
            wake.terminate();save()


if __name__=='__main__':main()
