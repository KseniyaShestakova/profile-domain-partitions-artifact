"""Run each upstream transfer in isolation; retain failed attempts as evidence."""
from pathlib import Path
import json,os,subprocess,sys,time
ROOT=Path(__file__).resolve().parents[2]
base=ROOT/'full_scale_benchmark/results/original_matrix_20261112'
output=base/'transfer';output.mkdir(parents=True,exist_ok=True)
manifest_path=base/'transfer_jobs.json'
manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else {'status':'running','jobs':[]}
for ds in ('tpch_0.01','imdb_1pct','financial','tpch_0.1','tpcds'):
 for method in ('factorjoin','bayescard','deepdb'):
  if any(x['dataset']==ds and x['method']==method for x in manifest['jobs']):continue
  command=[sys.executable,str(ROOT/'full_scale_benchmark/reproduction/original_transfer.py'),ds,method,'--output',str(output)]
  record={'dataset':ds,'method':method,'command':command,'status':'running'};manifest['jobs'].append(record);manifest_path.write_text(json.dumps(manifest,indent=2))
  tick=time.perf_counter()
  with (base/(ds+'_'+method+'.log')).open('w') as log:
   child=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
  record.update(status='complete' if child.returncode==0 else 'failed_or_partial',exit_code=child.returncode,wall_seconds=time.perf_counter()-tick)
  manifest_path.write_text(json.dumps(manifest,indent=2));print(ds,method,record['status'],flush=True)
manifest['status']='complete';manifest_path.write_text(json.dumps(manifest,indent=2))
