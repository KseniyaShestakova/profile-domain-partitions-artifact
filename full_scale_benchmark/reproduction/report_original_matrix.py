"""Select completed original-source transfers without accuracy-based selection.

Failed constructions remain evidence; historical adapted rows are retained only
where no original attempt produced estimates. Never overwrite raw run records.
"""
import hashlib,json,statistics,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from write_paper_results import executions
from report_sampling_ablation import distribution
BASE=ROOT/'full_scale_benchmark/results/original_matrix_20261112'
RESULTS=ROOT/'full_scale_benchmark/results'

def main():
 prior=json.loads((RESULTS/'conditional_paper_sources.json').read_text())
 backup=BASE/'previous_selected_sources.json'
 if not backup.exists():backup.write_text(json.dumps(prior,indent=2)+'\n')
 override_path=RESULTS/'paper_source_overrides.json';overrides=json.loads(override_path.read_text())
 selected=[];attempts=[]
 # Priority is configuration fidelity, never measured q-error or speed.
 # Reuse the already validated C++ comparisons; redundant retiming was stopped.
 folders=['price_tpcds_supplied','bayescard_explicit_types','transfer','factorjoin_fixed_start_key','factorjoin_naive','factorjoin_small_bins','followups','environment_retry','price_retry']
 candidates={}
 for folder in folders:
  for path in sorted((BASE/folder).glob('*/*/result.json')):
   d=json.loads(path.read_text());ds=path.parts[-3];method=path.parts[-2]
   if d.get('status') in ('running','starting') and d.get('stage')!='finished':
    attempts.append(dict(dataset=ds,method=method,source=str(path),status=d.get('status'),selected=False,note='Incomplete/terminated attempt; not publishable'));continue
   n=sum(r.get('estimate') is not None for r in d['rows'])
   attempts.append(dict(dataset=ds,method=method,source=str(path),status=d.get('status'),ce_coverage=n,error=d.get('error'),selected=False,
       query_failures=[dict(index=r['index'],error=r['error'].strip().splitlines()[-1]) for r in d['rows'] if r.get('error')]))
   reference=json.loads(Path(prior[ds]['sources']['conditional']['source']).read_text())['rows']
   if not n or len(d['rows'])!=len(reference):continue
   if method in ('deepdb','factorjoin','bayescard','price','lpbound'):
    validation=path.parent/'original_validation.json'
    assert validation.exists(),f'Validate original source before selection: {path}'
    assert json.loads(validation.read_text())['source_result_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
   if (ds,method) not in candidates or folder=='cpp':candidates[ds,method]=(path,d)
 for (ds,method),(path,d) in candidates.items():
  # STATS/full IMDb already had original RDC runs. Preserve those and add the
  # relationship strategy as an explicit alternative, never as a silent swap.
  if method=='deepdb' and ds in ('stats','imdb_full'):method='deepdb_relationship'
  good=[r for r in d['rows'] if r.get('estimate') is not None];q=distribution(good);times=executions(d)
  reference=json.loads(Path(prior[ds]['sources']['conditional']['source']).read_text())['rows']
  assert [(r['index'],r['sql'],r['truth']) for r in d['rows']]==[(r['index'],r['sql'],r['truth']) for r in reference]
  track='original_schema_transfer' if method not in ('block','conditional','workload_block') else 'validated_cpp_retimed'
  if method in ('deepdb','deepdb_relationship'):track='original_relationship_transfer'
  metrics=dict(method=method,track=track,ce_ms=1000*statistics.median(r['estimation_seconds'] for r in good),preprocessing_seconds=d['metrics'].get('preprocessing_seconds'),state_mib=d['metrics'].get('serialized_state_bytes',0)/2**20 if d['metrics'].get('serialized_state_bytes') is not None else None,q50=q['p50'],q95=q['p95'],accuracy=q,e2e_ms=1000*statistics.mean(times.values()) if times else None,ce_coverage=len(good),e2e_coverage=len(times))
  notes=d['metrics'].get('implementation',d.get('timing_design',''))
  if method=='price' and d['metrics'].get('column_metadata_kind')=='supplied_schema':
   notes='Original PRICE statistics/features/padding/checkpoint sequence; supplied schema metadata with numeric histograms and categorical summaries; no upstream source changes; shared optimizer/DuckDB E2E, online PG estimated inputs.'
  source=dict(dataset=ds,method=method,source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),track=track,notes=notes)
  overrides.setdefault(ds,{})[method]=dict(source=source,metrics=metrics)
  selected.append(dict(dataset=ds,method=method,source=str(path),metrics=metrics))
  next(x for x in attempts if x['source']==str(path))['selected']=True
 override_path.write_text(json.dumps(overrides,indent=2)+'\n')
 report=dict(scope='Original source algorithms with declared schemas/data transport. Existing successful original baseline results and validated C++ measurements retained. Redundant C++ retiming was stopped and is not selected.',selected=selected,attempts=attempts,unavailable={'flat':'Published multi-table pipeline not present in supplied FSPN artifact','sumrdf':'Original artifact is RDF/BGP; removing relational-to-RDF transport would change the benchmark. Retain explicitly adapted historical rows.'})
 (BASE/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
 print('Selected',len(selected),'completed result replacements; preserved',len(attempts)-len(selected),'attempt records')
if __name__=='__main__':main()
