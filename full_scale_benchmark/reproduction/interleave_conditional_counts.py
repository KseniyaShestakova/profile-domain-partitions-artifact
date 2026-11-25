"""Interleaved E2E timing on saved C++ states; preserves prior noisy cohorts."""
import argparse,copy,ctypes as C,hashlib,json,math,statistics,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common import full,query_text,sql,qerror,summary
import native_api as native
from build_paths import native_library
import duckdb
import optimizer

class Session:
    def __init__(self,path):
        self.handle=C.c_void_p()
        native.call('ce_session_open',str(path).encode(),C.byref(self.handle))
    def estimate(self,query):
        value=C.c_double();cache=C.c_size_t()
        native.call('ce_session_estimate',self.handle,query_text(query).encode(),C.byref(value),C.byref(cache))
        return value.value
    def close(self):native.lib.ce_session_close(self.handle)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,required=True);a=p.parse_args();root=a.input.resolve()
    output=root/'interleaved';output.mkdir(exist_ok=False)
    modes=['conditional_indexed','block','workload_block'];records={};sessions={}
    folders={m:('conditional' if m=='conditional_indexed' and not (root/m).exists() else m) for m in modes}
    native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
    native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes=[C.c_void_p];native.lib.ce_session_close.restype=None
    tables,domains,queries,compiled,*_=full.bench.study.load('imdb_full')
    db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
    for t,df in tables.items():
        db.register('input_frame',df);db.execute(f'CREATE TABLE "{t}" AS SELECT * FROM input_frame');db.unregister('input_frame')
    db.execute('ANALYZE');del tables
    for mode in modes:
        path=root/folders[mode]/'imdb_full/ours/result.json';old=json.loads(path.read_text());data=copy.deepcopy(old)
        data.update(status='running',stage='interleaved_execution',rows=[],preprocessing_source_result=str(path),preprocessing_source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),timing_design='All three saved C++ states in one process; query order fixed; method order rotated per query and repetition; three repetitions; prior build metrics retained')
        data['configuration']['execution_repeats']=3
        data['configuration']['output']=str(output/mode)
        data['timing_cohort']='interleaved_conditional_counts_20261109'
        data['inference_library_sha256']=hashlib.sha256(native_library().read_bytes()).hexdigest()
        directory=output/mode/'imdb_full/ours';directory.mkdir(parents=True)
        records[mode]=data
        sessions[mode]=Session(path.parent/('synopsis.bin' if mode=='conditional_indexed' else 'synopsis.txt'))
    def save():
        for mode,d in records.items():
            d['summary']=summary(d['rows']);path=output/mode/'imdb_full/ours/result.json';temp=path.with_suffix('.tmp');temp.write_text(json.dumps(d,indent=2)+'\n');temp.replace(path)
    save()
    try:
        for i,q in enumerate(compiled):
            rows={}
            for mode in modes:
                expected=next(r for r in json.loads((root/folders[mode]/'imdb_full/ours/result.json').read_text())['rows'] if r['index']==i)
                sessions[mode].estimate(q);ts=[];values=[]
                for _ in range(3):
                    tick=time.perf_counter();v=sessions[mode].estimate(q);ts.append(time.perf_counter()-tick);values.append(v)
                assert math.isclose(v,expected['estimate'],rel_tol=1e-12,abs_tol=1e-8)
                rows[mode]=dict(index=i,truth=queries[i]['truth'],sql=sql(q),estimate=v,error=None,qerror=qerror(v,queries[i]['truth']),estimation_seconds=statistics.median(ts),estimation_timings=ts,estimation_values=values,end_to_end=[])
                records[mode]['rows'].append(rows[mode])
            for repeat in range(3):
                start=(i+repeat)%len(modes)
                for mode in modes[start:]+modes[:start]:
                    execution=optimizer.execute(db,q,sessions[mode],queries[i]['truth'],60)
                    rows[mode]['end_to_end'].append(execution)
                    if execution['total_seconds']>10: print('long query repetition',i,repeat,mode,execution['total_seconds'],flush=True)
            save();print('query',i,{m:statistics.median(e['total_seconds'] for e in rows[m]['end_to_end']) for m in modes},flush=True)
        for d in records.values():d.update(status='complete',stage='finished')
    finally:
        save()
        for s in sessions.values():s.close()
        db.close()

if __name__=='__main__':main()
