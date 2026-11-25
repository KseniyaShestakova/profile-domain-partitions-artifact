import os
for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import sys,json,time,statistics
import numpy as np
R=Path(__file__).resolve().parent;root=R.parent
sys.path[:0]=[str(root/'benchmark_deps'),str(root/'reusable_ce')]
import experiment as e
ref=json.loads((root/'real_ce_benchmark/results.json').read_text())['rows'];compiled=[e.compile_query(r['sql']) for r in ref]
out={'description':'Fresh warm single-thread point-estimation pilot; parsing timed separately; original workload, not held-out.','configs':[]}
def evaluate(syn,sizes,method):
 rows=[]
 for i,(r,c) in enumerate(zip(ref,compiled)):
  ts=[]
  for rep in range(4):
   t=time.perf_counter();p,_=e.predict(c,syn,sizes);dt=time.perf_counter()-t
   if rep:ts.append(dt)
  rows.append(dict(query=i,truth=r['truth'],estimate=p,seconds=statistics.median(ts),axes=len(c[1])))
 return rows
for K in [64,256]:
 e.K=K;e.HEAD=K//4;tables,sizes,prep=e.prepare()
 for budget,kind,seeds in [(None,'full',[17])]+[(b,k,[17,29,43]) for b in [1024,8192,32768] for k in ['uniform','stratified_types']]:
  for seed in seeds:
   syn,meta=e.sample(tables,budget,kind,seed)
   rows=evaluate(syn,sizes,kind)
   out['configs'].append(dict(K=K,budget=budget,kind=kind,seed=seed,preparation=prep,synopsis=meta,rows=rows))
   (R/'points.json').write_text(json.dumps(out,indent=2));print(K,budget,kind,seed,flush=True)
   # Same uniform sample: actual-key join control for single-key stars only.
   if K==256 and kind=='uniform':
    rr=[]
    for i,(r,c) in enumerate(zip(ref,compiled)):
     if len(c[1])!=1:continue
     times=[]
     for rep in range(4):
      t=time.perf_counter();keys=None;val=None
      for table,kk,axes,preds in c[0]:
       a=syn[table];mask=np.isfinite(a[kk[0]])
       for col,op,v in preds:mask &=op(a[col],v)
       x,inverse=np.unique(a[kk[0]][mask],return_inverse=True);w=np.bincount(inverse,weights=a['__w'][mask])
       if keys is None:keys=x;val=w
       else:
        keys,lidx,ridx=np.intersect1d(keys,x,return_indices=True);val=val[lidx]*w[ridx]
      p=float(val.sum());dt=time.perf_counter()-t
      if rep:times.append(dt)
     rr.append(dict(query=i,truth=r['truth'],estimate=p,seconds=statistics.median(times),axes=1))
    out['configs'].append(dict(K=K,budget=budget,kind='actual_key_sample',seed=seed,preparation=prep,synopsis=meta,rows=rr))
    (R/'points.json').write_text(json.dumps(out,indent=2))
# Fresh native EXPLAIN, no exact execution needed here.
db,load=e.bm.load();rr=[]
for i,r in enumerate(ref):
 ts=[]
 for rep in range(4):
  t=time.perf_counter();plan=json.loads(db.execute('EXPLAIN (FORMAT JSON) '+r['sql']).fetchone()[1]);p=e.bm.estimate_node(plan[0]);dt=time.perf_counter()-t
  if rep:ts.append(dt)
 rr.append(dict(query=i,truth=r['truth'],estimate=p,seconds=statistics.median(ts),axes=len(compiled[i][1])))
out['native']={'load_seconds':load,'rows':rr};db.close()
(R/'points.json').write_text(json.dumps(out,indent=2));print('complete',flush=True)
