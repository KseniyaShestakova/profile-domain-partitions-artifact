"""Matched, rotated CE/E2E timing for original DeepDB and three saved C++ states.

Preprocessing is measured separately. This script holds all models warm and
never caches estimates. Run under deepdb_exclusive.py to exclude PRICE work.
"""
import argparse
import copy
import ctypes as C
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import time
import traceback
from datetime import datetime, timezone
from repro_paths import location, artifact_path, inference_state_path, configure
configure()

from deepdb_stats import OriginalStatsDeepDB, HERE
from common import full, sql, qerror, summary
import native_api as native
from build_paths import native_library
from interleave_conditional_counts import Session
import duckdb
import optimizer


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--artifact',type=Path,required=True)
    p.add_argument('--limit',type=int,default=0);p.add_argument('--output-name',default='final')
    a=p.parse_args();root=a.artifact.resolve();output=root/a.output_name
    output.mkdir(exist_ok=False)
    native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
    native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes=[C.c_void_p];native.lib.ce_session_close.restype=None
    tables,domains,queries,compiled,*_=full.bench.study.load('stats')
    db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
    for t,frame in tables.items():
        db.register('input_frame',frame);db.execute('CREATE TABLE "'+t+'" AS SELECT * FROM input_frame');db.unregister('input_frame')
    db.execute('ANALYZE')
    modes=['deepdb','block','workload_block','conditional'];records={};sessions={};previous={}
    code_paths=[HERE/'common.py', HERE/'optimizer.py', Path(native.__file__),
        Path(__file__), Path(__file__).with_name('deepdb_stats.py'), native_library()]
    code_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in code_paths}
    sources=json.loads((location('selected_sources')).read_text())['stats']['sources']
    for mode in modes:
        directory=output/'stats'/mode;directory.mkdir(parents=True)
        if mode=='deepdb':
            sessions[mode]=OriginalStatsDeepDB(tables,domains,None,directory,{},root)
            data=dict(dataset='stats',method='deepdb',metrics=sessions[mode].metrics)
        else:
            path=artifact_path(sources[mode]['source']);path=path if path.is_absolute() else HERE.parent/path
            assert hashlib.sha256(path.read_bytes()).hexdigest()==sources[mode]['sha256']
            previous[mode]=json.loads(path.read_text());data=copy.deepcopy(previous[mode])
            # The older sampling runs retain V1 text for loading and a separate
            # compact storage-size artifact. CC uses the supported packed format.
            state_path=inference_state_path(path, packed=mode=='conditional')
            sessions[mode]=Session(state_path)
            data['inference_state_path']=str(state_path)
            data['preprocessing_source_result']=str(path)
            data['preprocessing_source_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        data.update(status='running',stage='cardinality_estimation',rows=[],total_query_count=146,
            timing_cohort=root.name + '_interleaved',
            measurement_started_utc=datetime.now(timezone.utc).isoformat(),
            duckdb_version=duckdb.__version__,
            timing_scope='SQL/IR serialization, parsing, query preparation and inference; no answer caching',
            end_to_end_scope='Shared external DP join optimizer plus DuckDB execution with reordering disabled',
            timing_design='Four warm models; method order rotates per query and repetition; 3 CE and 3 E2E repetitions; exclusive PRICE/DeepDB machine lock',
            configuration=dict(repeats=3,execution_repeats=3,query_timeout=60.,seed=17,output=str(output)),
            implementation_hashes=code_hashes,
            inference_library_sha256=hashlib.sha256(native_library().read_bytes()).hexdigest())
        records[mode]=data
    del tables
    def save():
        for mode,d in records.items():
            d['summary']=summary(d['rows']);path=output/'stats'/mode/'result.json'
            temp=path.with_suffix('.tmp');temp.write_text(json.dumps(d,indent=2,allow_nan=False)+'\n');temp.replace(path)
    selected=range(min(a.limit,len(compiled)) if a.limit else len(compiled))
    try:
        for i in selected:
            q=compiled[i];rows={};times={m:[] for m in modes};values={m:[] for m in modes}
            order=modes[i%4:]+modes[:i%4]
            for mode in order:
                row=dict(index=i,truth=queries[i]['truth'],sql=sql(q),estimate=None,error=None,end_to_end=[])
                rows[mode]=row;records[mode]['rows'].append(row)
                try:sessions[mode].estimate(q)
                except Exception:row['error']=traceback.format_exc()
            for repeat in range(3):
                offset=(i+repeat)%4
                for mode in modes[offset:]+modes[:offset]:
                    if rows[mode]['error']:continue
                    try:
                        start=time.perf_counter();value=float(sessions[mode].estimate(q));elapsed=time.perf_counter()-start
                        assert math.isfinite(value) and value>=0
                        if mode in previous:
                            old=previous[mode]['rows'][i]['estimate']
                            assert math.isclose(value,old,rel_tol=1e-10,abs_tol=1e-7),(mode,i,value,old)
                        times[mode].append(elapsed);values[mode].append(value)
                    except Exception:rows[mode]['error']=traceback.format_exc()
            for mode in modes:
                if rows[mode]['error']:continue
                value=values[mode][-1];rows[mode].update(estimate=value,qerror=qerror(value,queries[i]['truth']),
                    estimation_seconds=statistics.median(times[mode]),estimation_timings=times[mode],estimation_values=values[mode])
            save();print('CE',i,{m:rows[m].get('qerror') for m in modes},flush=True)
        for d in records.values():d['stage']='query_execution'
        save()
        for i in selected:
            for repeat in range(3):
                offset=(i+repeat)%4
                for mode in modes[offset:]+modes[:offset]:
                    row=records[mode]['rows'][i]
                    if row['estimate'] is None or any(e['status']!='ok' for e in row['end_to_end']):continue
                    try:row['end_to_end'].append(optimizer.execute(db,compiled[i],sessions[mode],queries[i]['truth'],60.))
                    except Exception:row['end_to_end'].append(dict(status='failed_or_timeout',error=traceback.format_exc()))
            save();print('E2E',i,{m:[e['status'] for e in records[m]['rows'][i]['end_to_end']] for m in modes},flush=True)
        assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in code_hashes.items()), 'Benchmark code changed during measurement'
        for d in records.values():
            d['stage']='finished'
            d['code_integrity_verified']=True
            d['status']='complete' if all(r['error'] is None and len(r['end_to_end'])==3 and all(e['status']=='ok' for e in r['end_to_end']) for r in d['rows']) else 'partial_query_failures'
    finally:
        save()
        for s in sessions.values():
            if hasattr(s,'close'):s.close()
        db.close()

if __name__=='__main__':main()
