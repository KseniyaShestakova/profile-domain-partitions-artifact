import os
for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import sys,json,time,pickle,statistics
R=Path(__file__).resolve().parent;root=R.parent;sys.path.insert(0,str(root/'certification_50pct/FactorJoin'))
from Evaluation.training import train_one_stats  # Initialize upstream modules in training order.
model=root/'certification_50pct/fj-models/model_stats_greedy_200.pkl'
t=time.perf_counter();be=pickle.load(model.open('rb'))
for bn in be.bns.values():bn.init_inference_method()
out={'model_load_init_seconds':time.perf_counter()-t,'model_bytes':model.stat().st_size,'training':'Reuses earlier freshly trained seed-0 greedy/200 model; training not rerun in this pilot.','rows':[]}
ref=json.loads((root/'real_ce_benchmark/results.json').read_text())['rows']
for i,r in enumerate(ref):
 ts=[]
 for rep in range(4):
  t=time.perf_counter();p=float(be.get_cardinality_bound_one(r['sql'].strip().rstrip(';')));dt=time.perf_counter()-t
  if rep:ts.append(dt)
 out['rows'].append(dict(query=i,truth=r['truth'],estimate=p,seconds=statistics.median(ts)))
(R/'factorjoin.json').write_text(json.dumps(out,indent=2));print('FactorJoin repeated inference done')
