"""Report all fresh baseline outcomes; never drop exceptions or empty answers."""
from pathlib import Path
import json,numpy as np
R=Path(__file__).resolve().parent;out=R/'baseline_results'
def summary(rows):
 good=[r for r in rows if r.get('estimate') is not None and np.isfinite(r['estimate'])];pos=[r for r in good if r['truth']>0];qs=[max(max(r['estimate'],1)/r['truth'],r['truth']/max(r['estimate'],1)) for r in pos]
 return dict(queries=len(rows),successful=len(good),positive=len(pos),empty=sum(r['truth']==0 for r in rows),q50=float(np.median(qs)) if qs else None,q95=float(np.percentile(qs,95)) if qs else None,within50=sum(abs(r['estimate']-r['truth'])<=.5*r['truth'] for r in pos),false_zero=sum(r['estimate']==0 for r in pos),false_positive=sum(r['estimate']>0 and r['truth']==0 for r in good),median_ms=float(np.median([r['seconds']*1000 for r in good])) if good else None)
res=[]
for name in ['imdb_1pct','tpch_0.01','tpch_0.1']:
 base=json.loads((R/(name+'_results.json')).read_text());truth={q['query']:q['truth'] for q in base['queries']}
 for method in ['factorjoin','factorjoin_repaired','bayescard']:
  p=out/(name+'_'+method+'.json')
  if not p.exists():continue
  d=json.loads(p.read_text());res.append(dict(dataset=name,method=method,**summary(d['rows']),training_error=d.get('training_error'),training_seconds=d.get('training_seconds'),preprocessing_seconds=d.get('preprocessing_seconds'),model_bytes=d.get('model_bytes')))
 for c in base['configs']:
  if c['K']==256 and (c['kind']=='full' or c['kind']=='stratified' and c['budget']==8192):res.append(dict(dataset=name,method='block_'+c['kind'],seed=c['seed'],**summary([dict(r,truth=truth[r['query']]) for r in c['rows']])))
(out/'summary.json').write_text(json.dumps(res,indent=2));print(json.dumps(res,indent=2))
