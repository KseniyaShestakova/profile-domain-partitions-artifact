"""Retime the three selected C++ states on every dataset; retain measured build costs."""
import argparse,copy,ctypes as C,hashlib,json,math,statistics,sys,time,traceback
from pathlib import Path
from repro_paths import ROOT,location,artifact_path,inference_state_path,configure
configure();sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from common import full,sql,qerror,summary
import native_api as native
from build_paths import native_library
from interleave_conditional_counts import Session
import duckdb,optimizer

def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args()
 selected=json.loads(location('selected_sources').read_text())
 native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
 native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
 native.lib.ce_session_close.argtypes=[C.c_void_p];native.lib.ce_session_close.restype=None
 for ds,entry in selected.items():
  existing=a.output/ds/'conditional/result.json'
  if existing.exists():
   if all((a.output/ds/m/'result.json').exists() and json.loads((a.output/ds/m/'result.json').read_text()).get('status')=='complete' for m in ('block','workload_block','conditional')):continue
   raise RuntimeError(f'Incomplete checkpoint for {ds}; preserve it and use a fresh output directory, rather than silently skipping it')
  tables,domains,queries,compiled,*_=full.bench.study.load(ds)
  db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
  for t,frame in tables.items():db.register('frame',frame);db.execute('CREATE TABLE "'+t+'" AS SELECT * FROM frame');db.unregister('frame')
  db.execute('ANALYZE');del tables
  models={};records={};previous={};modes=['block','workload_block','conditional']
  for mode in modes:
   path=artifact_path(entry['sources'][mode]['source']);previous[mode]=json.loads(path.read_text())
   state=inference_state_path(path,packed=mode=='conditional');models[mode]=Session(state)
   data=copy.deepcopy(previous[mode]);data['metrics']=dict(data['metrics'],preprocessing_seconds=entry['metrics'][mode]['preprocessing_seconds'])
   data.update(status='running',stage='inference',rows=[],preprocessing_source_result=str(path),preprocessing_source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),inference_state_path=str(state),timing_cohort='original_matrix_20261112_cpp_rotated',inference_library_sha256=hashlib.sha256(native_library().read_bytes()).hexdigest(),configuration=dict(repeats=3,execution_repeats=3,query_timeout=60,seed=17),timing_design='Fresh 3 CE/E2E repetitions; three C++ variants rotate; prior measured build costs retained')
   directory=a.output/ds/mode;directory.mkdir(parents=True);records[mode]=data
  def save():
   for mode,data in records.items():
    data['summary']=summary(data['rows']);path=a.output/ds/mode/'result.json';tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,indent=2)+'\n');tmp.replace(path)
  try:
   for i,q in enumerate(compiled):
    for mode in modes:
     old=previous[mode]['rows'][i];assert (old['sql'],old['truth'])==(sql(q),queries[i]['truth'])
     models[mode].estimate(q);ts=[]
     for _ in range(3):tick=time.perf_counter();v=models[mode].estimate(q);ts.append(time.perf_counter()-tick)
     assert math.isclose(v,old['estimate'],rel_tol=1e-10,abs_tol=1e-8),(ds,mode,i,v,old['estimate'])
     records[mode]['rows'].append(dict(index=i,sql=sql(q),truth=queries[i]['truth'],estimate=v,qerror=qerror(v,queries[i]['truth']),error=None,estimation_seconds=statistics.median(ts),estimation_timings=ts,end_to_end=[]))
    for repeat in range(3):
     start=(i+repeat)%3
     for mode in modes[start:]+modes[:start]:
      try:e=optimizer.execute(db,q,models[mode],queries[i]['truth'],60)
      except Exception:e=dict(status='failed',error=traceback.format_exc())
      records[mode]['rows'][-1]['end_to_end'].append(e)
    save();print(ds,i,flush=True)
   for data in records.values():data.update(status='complete',stage='finished')
  finally:
   save()
   for model in models.values():model.close()
   db.close()
if __name__=='__main__':main()
