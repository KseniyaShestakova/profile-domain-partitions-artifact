"""Check serialized reconstruction state against measured predictions."""
import sys,json,pickle,math,gc
from pathlib import Path
HERE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(HERE))
from common import DATASETS,full
from adapters.flat_reimplementation import save_json

def audit(run):
 records=[]
 for name in DATASETS:
  p=run/name/'flat_reimplementation_grouped/result.json';d=json.load(open(p));tables,domains,queries,compiled,*_=full.bench.study.load(name)
  with Path(d['inference_state_path']).open('rb') as f:estimator=pickle.load(f)
  probes=sorted(set([0,len(compiled)//2,len(compiled)-1]));checks=[]
  for i in probes:
   row=next(x for x in d['rows'] if x['index']==i)
   if row['estimate'] is None:continue
   value=estimator.estimate(compiled[i]);assert math.isclose(value,row['estimate'],rel_tol=1e-12,abs_tol=1e-9),(name,i,value,row['estimate']);checks.append(dict(index=i,measured=row['estimate'],reloaded=value))
  records.append(dict(dataset=name,status='passed',queries=checks));print('RELOAD',name,'passed',flush=True);del tables,estimator,queries,compiled;gc.collect()
 result=dict(status='passed',datasets=records,note='Inference only; no model training or timing replacement.');save_json(run/'reload_audit.json',result);return result
if __name__=='__main__':audit(Path(sys.argv[1]).resolve())
