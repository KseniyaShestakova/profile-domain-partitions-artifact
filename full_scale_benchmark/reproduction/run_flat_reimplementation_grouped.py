"""Checkpointed serial seven-dataset independent FLAT reconstruction benchmark."""
import os
for key in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS']:os.environ[key]='1'
import argparse,sys,json,time,traceback,hashlib,statistics,math,pickle,gc,csv
from pathlib import Path
from datetime import datetime,timezone
HERE=Path(__file__).resolve().parents[1];ROOT=HERE.parent;sys.path.insert(0,str(HERE))
from common import full,sql,qerror,DATASETS
from adapters.flat_reimplementation_grouped import Estimator,save_json
import optimizer,numpy as np,duckdb

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def utc():return datetime.now(timezone.utc).isoformat()
def run_dataset(args,name):
 folder=args.output/name/'flat_reimplementation_grouped';folder.mkdir(parents=True,exist_ok=True);path=folder/'result.json'
 result=json.loads(path.read_text()) if path.exists() else dict(dataset=name,method='flat_reimplementation_grouped',implementation='Independent paper-based reconstruction; correlation-based table groups',status='starting',rows=[],metrics={},configuration=dict(seed=17,repeats=3,execution_repeats=3,training_rows=args.training_rows,rdc_sample=args.rdc_sample,timeout=args.query_timeout),accuracy_aggregation='median_of_three_estimates',started_utc=utc())
 if result['status']=='complete':print('SKIP COMPLETE',name,flush=True);return
 hashes={str(HERE/'adapters/flat_reimplementation.py'):sha(HERE/'adapters/flat_reimplementation.py'),str(HERE/'adapters/flat_reimplementation_grouped.py'):sha(HERE/'adapters/flat_reimplementation_grouped.py'),str(Path(__file__).resolve()):sha(__file__)}
 if 'implementation_hashes' in result and result['implementation_hashes']!=hashes:raise ValueError('Source changed since this dataset started; choose a new output directory')
 result['implementation_hashes']=hashes
 def save():save_json(path,result)
 result.update(status='running',stage='loading');save();tick=time.perf_counter()
 tables,domains,queries,compiled,*_=full.bench.study.load(name)
 result.update(total_query_count=len(compiled),source_rows={t:len(df) for t,df in tables.items()},source_columns={t:list(df.columns) for t,df in tables.items()},workload_sha256=hashlib.sha256(json.dumps([(sql(q),queries[i]['truth']) for i,q in enumerate(compiled)],sort_keys=True).encode()).hexdigest())
 db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
 for t,df in tables.items():
  db.register('input_frame',df);db.execute('CREATE TABLE "'+t+'" AS SELECT * FROM input_frame');db.unregister('input_frame')
 db.execute('ANALYZE');result['source_and_executor_load_seconds']=time.perf_counter()-tick;result['duckdb_version']=duckdb.__version__;result['stage']='training';save()
 config=dict(seed=17,queries=compiled,training_rows=args.training_rows,rdc_sample=args.rdc_sample)
 tick=time.perf_counter();estimator=Estimator(tables,domains,{},folder/'models',config);result['metrics']=estimator.metrics;result['metrics']['current_build_or_reload_wall_seconds']=time.perf_counter()-tick
 # Save whole deployment metadata as well as individually checkpointed trained models.
 state=folder/'estimator.pkl'
 if not state.exists():
  tmp=state.with_suffix('.tmp')
  with tmp.open('wb') as f:pickle.dump(estimator,f,pickle.HIGHEST_PROTOCOL)
  tmp.replace(state)
 result['metrics']['serialized_state_bytes']=state.stat().st_size;result['inference_state_path']=str(state);result['inference_state_sha256']=sha(state)
 del tables,config;gc.collect();result['stage']='cardinality_estimation';save()
 rows={r['index']:r for r in result['rows']}
 for i,q in enumerate(compiled):
  if i in rows:continue
  row=dict(index=i,truth=queries[i]['truth'],sql=sql(q),estimate=None,error=None)
  try:
   estimator.estimate(q);times=[];values=[]
   for rep in range(3):
    tick=time.perf_counter();value=estimator.estimate(q);times.append(time.perf_counter()-tick);values.append(value)
   if not all(math.isfinite(v) and v>=0 for v in values):raise ValueError('Invalid estimates')
   median=statistics.median(values);row.update(estimate=median,qerror=qerror(median,row['truth']),estimation_values=values,estimation_timings=times,estimation_seconds=statistics.median(times))
  except Exception:row['error']=traceback.format_exc()
  result['rows'].append(row);save();print('CE',name,i,row['estimate'],flush=True)
 result['stage']='query_execution';save()
 for row in result['rows']:
  if row['estimate'] is None:continue
  for rep in range(len(row.get('end_to_end',[])),3):
   try:sample=optimizer.execute(db,compiled[row['index']],estimator,row['truth'],args.query_timeout)
   except Exception:sample=dict(status='failed_or_timeout',error=traceback.format_exc())
   row.setdefault('end_to_end',[]).append(sample);save();print('EE',name,row['index'],rep,sample['status'],flush=True)
 result.update(status='complete',stage='finished',finished_utc=utc());result['coverage']=dict(ce=sum(r['estimate'] is not None for r in result['rows']),e2e=sum(len(r.get('end_to_end',[]))==3 and all(e['status']=='ok' for e in r['end_to_end']) for r in result['rows']),execution_samples=sum(e['status']=='ok' for r in result['rows'] for e in r.get('end_to_end',[])))
 save();db.close();print('COMPLETE',name,result['coverage'],flush=True)

def report(output):
 rows=[];issues=[]
 for name in DATASETS:
  path=output/name/'flat_reimplementation_grouped/result.json'
  if not path.exists():continue
  d=json.loads(path.read_text());good=[r for r in d['rows'] if r['estimate'] is not None];qs=[r['qerror'] for r in good];ee=[statistics.mean([e['total_seconds'] for e in r.get('end_to_end',[]) if e['status']=='ok']) for r in good if len(r.get('end_to_end',[]))==3 and all(e['status']=='ok' for e in r['end_to_end'])]
  rows.append(dict(dataset=name,status=d['status'],queries=d['total_query_count'],ce=len(good),e2e=len(ee),q50=float(np.quantile(qs,.5)) if qs else None,q95=float(np.quantile(qs,.95)) if qs else None,ce_median_ms=1000*statistics.median([r['estimation_seconds'] for r in good]) if good else None,e2e_mean_ms=1000*statistics.mean(ee) if ee else None,preprocessing_seconds=d['metrics'].get('preprocessing_seconds'),state_bytes=d['metrics'].get('serialized_state_bytes'),result=str(path)))
  for r in d['rows']:
   if r['estimate'] is not None and (len(r.get('estimation_values',[]))!=3 or (d['status']=='complete' and len(r.get('end_to_end',[]))!=3)):issues.append([name,r['index'],'repetition_contract'])
 if rows:
  with (output/'metrics.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
 save_json(output/'audit.json',dict(status='passed' if len(rows)==7 and all(r['status']=='complete' for r in rows) and not issues else 'incomplete',datasets=len(rows),issues=issues,results=rows,accuracy_aggregation='median_of_three_estimates',original_author_implementation=False))
 lines=['# FLAT reimplementation measurements','','Independent reconstruction, not the original unpublished relational FLAT implementation. Correlation-based join-template groups; sparse empirical histograms; bounded conditional grids. Exact unfiltered tree populations and degree messages are construction inputs; no filtered query answers are used to train or select models. Three CE and execution repetitions. Median estimate before q-error; median CE timing; mean successful execution timing. Coverage failures and timeouts are retained. No historical FLAT runtime/model-size comparison is claimed.','','| Dataset | CE | E2E | q50 | q95 | Mean E2E ms |','|---|---:|---:|---:|---:|---:|']
 for r in rows:lines.append('| '+ ' | '.join(str(r[k]) for k in ['dataset','ce','e2e','q50','q95','e2e_mean_ms'])+' |')
 (output/'report.md').write_text('\n'.join(lines)+'\n\nSee DESIGN.md, semantic_audit.json, audit.json and per-query result JSONs for settings and failures.\n')

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--datasets',nargs='+',default=list(DATASETS),choices=DATASETS);p.add_argument('--training-rows',type=int,default=100000);p.add_argument('--rdc-sample',type=int,default=1024);p.add_argument('--query-timeout',type=float,default=60);p.add_argument('--worker',choices=DATASETS);p.add_argument('--report-only',action='store_true');args=p.parse_args();args.output=args.output.resolve();args.output.mkdir(parents=True,exist_ok=True)
 if args.report_only:report(args.output)
 elif args.worker:run_dataset(args,args.worker)
 else:
  import subprocess
  jobs=[]
  for name in args.datasets:
   argv=[sys.executable,str(Path(__file__).resolve()),'--worker',name,'--output',str(args.output),'--training-rows',str(args.training_rows),'--rdc-sample',str(args.rdc_sample),'--query-timeout',str(args.query_timeout)];job=dict(dataset=name,started_utc=utc(),status='running');jobs.append(job);save_json(args.output/'jobs.json',dict(status='running',jobs=jobs))
   with (args.output/(name+'.log')).open('a') as log:child=subprocess.run(argv,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
   job.update(status='complete' if child.returncode==0 else 'failed',exit_code=child.returncode,finished_utc=utc());save_json(args.output/'jobs.json',dict(status='running',jobs=jobs));report(args.output)
  save_json(args.output/'jobs.json',dict(status='complete',jobs=jobs));report(args.output)
