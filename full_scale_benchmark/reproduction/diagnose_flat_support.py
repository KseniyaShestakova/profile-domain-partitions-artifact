"""Post-measurement support audit; labels are never supplied to training."""
import sys,json,pickle
from pathlib import Path
HERE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(HERE))
from common import full
from adapters.flat_reimplementation_grouped import signature,covers,save_json

def diagnose(run):
 path=run/'stats/flat_reimplementation_grouped/result.json';d=json.load(open(path))
 with Path(d['inference_state_path']).open('rb') as f:estimator=pickle.load(f)
 tables,domains,queries,compiled,*_=full.bench.study.load('stats');records=[]
 for row in d['rows']:
  if row['estimate']!=0 or row['truth']<=0:continue
  q=compiled[row['index']];ts=estimator.topologies[signature(q)];record=dict(index=row['index'],truth=row['truth'],estimate=row['estimate'],components=[])
  for ns,es in ts:
   model=next(m for m in estimator.models if covers(m.names,m.edges,ns,es));mask=sum(1<<model.names.index(t) for t in ns);index=model.masks.index(mask);part=[a for a in q[0] if a[0] in ns];component=dict(selected_tables=ns,model_tables=model.names,groups=[g.names for g in model.groups],outer_population=model.outer_populations[index],training_rows=model.sample_rows)
   if len(model.groups)==1 and set(ns)==set(model.names):component['expected_filtered_training_rows_for_full_group']=model.sample_rows*row['truth']/model.outer_populations[index]
   unsupported=[]
   for i,(t,cols,axes,preds) in enumerate(part):
    for predicate in preds:
     atomlist=[(a,b,c,[]) for a,b,c,_ in part];atomlist[i]=(t,cols,axes,[predicate])
     if model.estimate(atomlist)==0:unsupported.append(dict(table=t,column=predicate[0],operator=predicate[1].__name__,value=float(predicate[2])))
   component['single_predicates_with_zero_estimated_support']=unsupported;record['components'].append(component)
  records.append(record)
 result=dict(status='completed',scope='Post-measurement diagnosis only, not a parity certification',false_zero_queries=len(records),full_group_cases_with_expected_support_below_one=sum(c.get('expected_filtered_training_rows_for_full_group',float('inf'))<1 for r in records for c in r['components']),rows=records,interpretation='Zero estimates can arise from missing marginal/joint support and bounded density/grid approximations. Expected support below one demonstrates rare-event difficulty in uniformly sampled denormalized groups. This does not establish the original author implementation\'s behavior.')
 save_json(run/'support_diagnostics.json',result);print(json.dumps({k:v for k,v in result.items() if k!='rows'},indent=2));return result
if __name__=='__main__':diagnose(Path(sys.argv[1]).resolve())
