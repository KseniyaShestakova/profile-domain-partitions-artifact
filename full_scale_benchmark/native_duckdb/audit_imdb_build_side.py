"""Query49 estimate-only counterfactual: native DuckDB chooses every plan."""
import argparse
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
from native_duckdb.audit_imdb_injection import estimates,save,signature,verify_trace,profile_plan
from native_duckdb.connection import Connection
from native_optimizer import verify_plan


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(exist_ok=True)
    state=dict(status='waiting_for_exclusive_lock',started_utc=datetime.now(timezone.utc).isoformat(),
               scope='Diagnostic cardinality perturbation; no optimizer rules or cost functions changed. Oracle values are not CC predictions or benchmark results.')
    save(out/'build_side.json',state)
    with (HERE/'results/benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(__import__('os').getpid())])
        db=None
        try:
            state['status']='loading_query49_tables';save(out/'build_side.json',state)
            base=HERE/'results/native_duckdb_indexed_20261126/pk_fk/imdb_full'
            rows={m:next(r for r in json.loads((base/m/'result.json').read_text())['rows'] if r['index']==49) for m in ('conditional','postgres')}
            db=Connection(HERE/'native_duckdb/build/libduckdb.dylib')
            db.query("SET threads=1; SET memory_limit='8GB'; SET disabled_optimizers=''")
            db.query("ATTACH '"+str(ROOT/'imdb_full_study/data/imdb_full.duckdb')+"' AS source (READ_ONLY)")
            for table in ('title','movie_info','movie_companies','cast_info'):
                db.query(f'CREATE TABLE "{table}" AS SELECT * FROM source."{table}"')
            db.query('DETACH source; ANALYZE')
            db.query('CREATE UNIQUE INDEX cardest_pk_title_id ON title(id)')
            for table in ('movie_info','movie_companies','cast_info'):
                db.query(f'CREATE INDEX cardest_fk_{table}_movie_id ON "{table}"(movie_id)')
            exact_sql='SELECT count(*) FROM title a0,movie_info a1,movie_companies a2 WHERE a0.production_year>2000 AND a1.movie_id=a0.id AND a1.info_type_id=16 AND a2.movie_id=a0.id'
            exact=int(db.query(exact_sql)[0][0]);assert exact==6621483
            key=('movie_companies','movie_info','title')
            cc=estimates(rows['conditional']['end_to_end'][0]);pg=estimates(rows['postgres']['end_to_end'][0])
            variants={'cc':cc,'postgres':pg,'cc_exact_one_subset':dict(cc,**{}) ,'cc_postgres_one_subset':dict(cc)}
            variants['cc_exact_one_subset'][key]=exact
            variants['cc_postgres_one_subset'][key]=pg[key]
            state.update(status='explaining_counterfactuals',perturbed_subset=list(key),exact_subset_count=exact,exact_subset_sql=exact_sql,
                cc_subset_estimate=cc[key],postgres_subset_estimate=pg[key],results={})
            save(out/'build_side.json',state)
            def plan(values):
                db.install(values)
                physical=json.loads(db.query('EXPLAIN (FORMAT JSON) '+rows['conditional']['sql'])[0][1])
                verify_trace(db.trace(),values);verify_plan(physical,values)
                db.install({})
                return physical
            def right_tables(physical):
                join=physical[0]['children'][0]
                def tables(n):
                    return [n['extra_info']['Table']] if 'Table' in n.get('extra_info',{}) else [t for c in n.get('children',[]) for t in tables(c)]
                return sorted(tables(join['children'][1]))
            for name,values in variants.items():
                physical=plan(values)
                state['results'][name]=dict(plan=physical,signature=signature(physical[0]),build_tables=right_tables(physical),timings=[])
            lo,hi=1000000,12000000
            for _ in range(24):
                middle=(lo+hi)//2
                test=dict(cc);test[key]=float(middle)
                if right_tables(plan(test))==['cast_info']:hi=middle
                else:lo=middle+1
            state['one_subset_flip_threshold']=hi
            save(out/'build_side.json',state)
            for repetition in range(-1,3):
                names=list(variants)
                names=names[repetition%len(names):]+names[:repetition%len(names)]
                for name in names:
                    state.update(status='executing_counterfactual',active=dict(variant=name,repetition=repetition));save(out/'build_side.json',state)
                    db.install(variants[name]);prepared=db.prepare(rows['conditional']['sql']);verify_trace(db.trace(),variants[name]);tick=time.perf_counter()
                    try:count=int(db.execute_prepared(prepared)[0][0])
                    finally:db.destroy_prepared(prepared)
                    elapsed=time.perf_counter()-tick;db.install({})
                    assert count==rows['conditional']['truth']
                    if repetition>=0:state['results'][name]['timings'].append(elapsed)
                    save(out/'build_side.json',state)
            state.update(status='complete',active=None,finished_utc=datetime.now(timezone.utc).isoformat())
            for r in state['results'].values():r['median_execution_seconds']=statistics.median(r['timings'])
        finally:
            if db:db.close()
            wake.terminate();save(out/'build_side.json',state)


if __name__=='__main__':main()
