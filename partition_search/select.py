"""Apply the declared screening gates; never choose a fortunate sampling seed."""
import json
from pathlib import Path
from search import metric,METHODS,KS,BUDGETS,SEEDS
R=Path(__file__).resolve().parent;ROOT=R.parent
names=['imdb_1pct','tpch_0.01','tpch_0.1']
sources={name:json.loads((R/f'{name}_results.json').read_text()) for name in names}
result=dict(retained_algorithms=[],scope='Exploratory screen on three packaged relational datasets; rejected before STATS/cycle validation when a necessary gate fails.',datasets={})
for name,d in sources.items():
 raw=json.loads((ROOT/'multidataset_study'/f'{name}_results.json').read_text());truth={q['query']:q['truth'] for q in raw['queries']}
 baselines={}
 for meth in ['factorjoin_repaired','bayescard']:
  x=json.loads((ROOT/'multidataset_study/baseline_results'/f'{name}_{meth}.json').read_text())
  baselines[meth]=metric(x['rows'])
 baselines['DuckDB']=metric([dict(truth=q['truth'],estimate=q['native_estimate']) for q in raw['queries']])
 x=json.loads((ROOT/'preliminary_comparison'/f'{name}_conditional_histogram.json').read_text())
 baselines['FactorJoin_histogram_means']=metric([dict(truth=q['truth'],estimate=q['conditional_histogram']) for q in x['rows']])
 for c in raw['configs']:
  if c['K']==256 and c['budget']==8192 and c['kind']=='uniform':
   for key,label in [('estimate','uniform_block'),('actual_key_estimate','actual_key_sample')]:
    baselines[f'{label}_seed{c["seed"]}']=metric([dict(truth=truth[q['query']],estimate=q[key]) for q in c['rows']])
 subset=None
 if name=='imdb_1pct':
  import csv
  subset={q['query']:q['truth'] for q in json.loads((ROOT/'preliminary_comparison/sumrdf_imdb_queries.json').read_text())}
  sumrdf=metric([dict(truth=subset[int(q['query'])],estimate=float(q['estimate'])) for q in csv.DictReader((ROOT/'preliminary_comparison/sumrdf_imdb.csv').open())])
 groups=[]
 for method in METHODS:
  for K in KS:
   for budget in BUDGETS:
    cc=[c for c in d['configs'] if c['method']==method and c['K']==K and c['budget']==budget];assert len(cc)==3
    failures=[];ratios=[]
    for c in cc:
     ref=next(r for r in d['reference'] if r['seed']==c['seed']);ratio=c['payload']['total_bytes']/ref['payload']['total_bytes'];ratios.append(ratio)
     if ratio>=1:failures.append(f'seed{c["seed"]}: not smaller')
     for base,score in baselines.items():
      for key in ['median','p95']:
       if c['metric'][key]>=score[key]:failures.append(f'seed{c["seed"]}: {key} not better than {base}')
     if subset is not None:
      score=metric([q for q in c['rows'] if q['query'] in subset])
      if not all(score[k]<sumrdf[k] for k in ['median','p95']):failures.append(f'seed{c["seed"]}: SumRDF subset')
     # Do not credit additional false zeros as an accuracy win.
     if c['metric']['false_zeros']>0:failures.append(f'seed{c["seed"]}: false zeros on nonempty queries')
    groups.append(dict(method=method,K=K,budget=budget,passes=not failures,failures=failures,median_range=[min(c['metric']['median'] for c in cc),max(c['metric']['median'] for c in cc)],p95_range=[min(c['metric']['p95'] for c in cc),max(c['metric']['p95'] for c in cc)],payload_ratio_range=[min(ratios),max(ratios)]))
 result['datasets'][name]=dict(baselines=baselines,groups=groups)
 if subset is not None:result['datasets'][name]['SumRDF_equality_subset']=sumrdf
# Even allowing per-dataset K/budget tuning, each family needs one passing group
# on every dataset before further validation is justified.
for method in METHODS:
 if all(any(g['method']==method and g['passes'] for g in result['datasets'][n]['groups']) for n in names):result['retained_algorithms'].append(method)
result['configuration_count']=sum(len(d['configs']) for d in sources.values())
result['fresh_query_predictions']=sum(len(c['rows']) for d in sources.values() for c in d['configs'])
result['reference_predictions_verified']=sum(len(next(c for c in d['configs'] if c['budget'] is None)['rows'])*len(SEEDS) for d in sources.values())
(R/'selection.json').write_text(json.dumps(result,indent=2));(R/'retained_algorithms.json').write_text(json.dumps(result['retained_algorithms'],indent=2)+'\n')
print('retained',result['retained_algorithms'],'configs',result['configuration_count'],'predictions',result['fresh_query_predictions'])
for n,d in result['datasets'].items():
 print(n,'passing configurations',sum(g['passes'] for g in d['groups']))
 for method in METHODS:
  best=min([g for g in d['groups'] if g['method']==method],key=lambda g:g['p95_range'][1]);print(method,best['K'],best['budget'],best['median_range'],best['p95_range'],best['payload_ratio_range'])
