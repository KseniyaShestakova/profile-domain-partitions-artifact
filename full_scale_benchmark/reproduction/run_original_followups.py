"""Additional original implementations and explicitly labelled upstream alternatives."""
from pathlib import Path
import json,subprocess,sys,time,os
ROOT=Path(__file__).resolve().parents[2];base=ROOT/'full_scale_benchmark/results/original_matrix_20261112';out=base/'followups'
path=base/'followup_jobs.json';manifest=json.loads(path.read_text()) if path.exists() else {'status':'running','jobs':[]}
legacy=ROOT/'multidataset_study/bc-env/bin/python';modern=ROOT/'full_scale_benchmark/reproduction/lp-env/bin/python';scripts=ROOT/'full_scale_benchmark/reproduction'
jobs=[]
for ds in ('tpch_0.01','imdb_1pct','financial','tpch_0.1','tpcds'):
 jobs.append((ds,'lpbound',[str(legacy),str(scripts/'lpbound_transfer.py'),ds,'--output',str(out)]))
for ds in ('imdb_1pct','financial','tpch_0.01','tpch_0.1'):
 jobs.append((ds,'price',[str(legacy),str(scripts/'run_price_shared_duckdb.py'),'--output',str(out),'--datasets',ds]))
for ds in ('tpch_0.01','stats','imdb_full'):
 jobs.append((ds,'deepdb',[str(legacy),str(scripts/'original_transfer.py'),ds,'deepdb','--output',str(out)]))
for ds,method,command in jobs:
 if any(x['dataset']==ds and x['method']==method for x in manifest['jobs']):continue
 record=dict(dataset=ds,method=method,command=command,status='running');manifest['jobs'].append(record);path.write_text(json.dumps(manifest,indent=2))
 tick=time.perf_counter()
 with (base/(ds+'_'+method+'_followup.log')).open('w') as log:
  try:code=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=7200).returncode
  except subprocess.TimeoutExpired:code=124
 record.update(status='complete' if code==0 else 'failed_or_partial',exit_code=code,wall_seconds=time.perf_counter()-tick);path.write_text(json.dumps(manifest,indent=2));print(ds,method,record['status'],flush=True)
manifest['status']='complete';path.write_text(json.dumps(manifest,indent=2))
