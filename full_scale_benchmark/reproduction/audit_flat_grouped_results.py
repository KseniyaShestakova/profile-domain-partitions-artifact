"""Audit separate FLAT reconstruction measurements; never promote manuscript inputs."""
import sys,json,csv,statistics,hashlib,math
from pathlib import Path
from datetime import datetime,timezone
import numpy as np
ROOT=Path(__file__).resolve().parents[2];HERE=ROOT/'full_scale_benchmark';sys.path.insert(0,str(HERE))
from common import DATASETS
from adapters.flat_reimplementation_grouped import save_json

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def audit(run):
 prior=ROOT/'full_scale_benchmark/results/full_rerun_20261116';plan=json.load(open(prior/'plan.json'));cells=[];issues=[];gaps=[];allhashes={};fingerprints={}
 for name in DATASETS:
  p=run/name/'flat_reimplementation_grouped/result.json'
  if not p.exists():issues.append(dict(dataset=name,reason='missing result'));continue
  d=json.load(open(p));ref=next(c for c in plan['cells'] if c['dataset']==name and c['method']=='block');old=json.load(open(ref['result']));byid={r['index']:r for r in old['rows']};failures=[];eeissues=[]
  if d['status']!='complete' or len(d['rows'])!=d['total_query_count'] or len(d['rows'])!=old['total_query_count']:issues.append(dict(dataset=name,reason='incomplete coverage records'))
  if d['workload_sha256']!=old['workload_sha256']:issues.append(dict(dataset=name,reason='workload hash mismatch'))
  qs=[];lat=[];totals=[]
  for r in d['rows']:
   o=byid[r['index']]
   if (r['sql'],r['truth'])!=(o['sql'],o['truth']):issues.append(dict(dataset=name,query=r['index'],reason='query identity mismatch'))
   if r['estimate'] is None:
    failures.append(dict(query=r['index'],error=r['error']));continue
   vals=r.get('estimation_values',[])
   if len(vals)!=3 or len(r.get('estimation_timings',[]))!=3 or not all(math.isfinite(v) and v>=0 for v in vals):issues.append(dict(dataset=name,query=r['index'],reason='invalid CE repetition contract'));continue
   med=statistics.median(vals);expected=max(max(med,1)/max(r['truth'],1),max(r['truth'],1)/max(med,1))
   if r['estimate']!=med or not math.isclose(r['qerror'],expected,rel_tol=1e-12):issues.append(dict(dataset=name,query=r['index'],reason='median accuracy mismatch'))
   qs.append(expected);lat.append(statistics.median(r['estimation_timings']));es=r.get('end_to_end',[])
   if len(es)!=3:issues.append(dict(dataset=name,query=r['index'],reason='incomplete execution repetitions'))
   if len(es)==3 and all(e['status']=='ok' for e in es):
    totals.append(statistics.mean(e['total_seconds'] for e in es))
    if any(e.get('physical_order_verified') is False for e in es):issues.append(dict(dataset=name,query=r['index'],reason='physical plan order mismatch'))
   else:eeissues.append(dict(query=r['index'],samples=es))
  if failures or eeissues:gaps.append(dict(dataset=name,ce_failures=failures,execution_failures=eeissues))
  for path,digest in d['implementation_hashes'].items():
   fingerprints[path]=digest
   if sha(path)!=digest:issues.append(dict(dataset=name,reason='source hash mismatch',path=path))
  state=Path(d['inference_state_path']);allhashes[str(state)]=sha(state)
  if allhashes[str(state)]!=d['inference_state_sha256']:issues.append(dict(dataset=name,reason='state hash mismatch'))
  m=d['metrics'];cells.append(dict(dataset=name,method='flat_reimplementation_grouped',queries=d['total_query_count'],ce_coverage=len(qs),e2e_coverage=len(totals),q50=float(np.quantile(qs,.5)) if qs else None,q95=float(np.quantile(qs,.95)) if qs else None,ce_median_ms=1000*statistics.median(lat) if lat else None,e2e_mean_ms=1000*statistics.mean(totals) if totals else None,preprocessing_seconds=m['preprocessing_seconds'],state_bytes=m['serialized_state_bytes'],models=m['models'],successful_execution_samples=sum(e['status']=='ok' for r in d['rows'] for e in r.get('end_to_end',[])),result=str(p)))
 # Verify completed previous cohort report/measurement protection independently.
 completed=json.load(open(prior/'COMPLETED.json'));previous_intact={n:sha(prior/n)==h for n,h in completed['verification_files_sha256'].items()}
 if not all(previous_intact.values()):issues.append(dict(reason='prior cohort reporting artifact changed',files=[n for n,ok in previous_intact.items() if not ok]))
 comparisons=[]
 for c in cells:
  for m in ['block','workload_block','conditional']:
   with (prior/'metrics.csv').open() as f:ref=next(r for r in csv.DictReader(f) if r['dataset']==c['dataset'] and r['method']==m)
   ratios={k:c[k]/float(ref[k]) if c[k] is not None and float(ref[k]) else None for k in ['q50','q95','e2e_mean_ms','ce_median_ms']};comparisons.append(dict(dataset=c['dataset'],reference_method=m,ratios=ratios))
 # Archived author estimates: descriptive accuracy reference only, matched on SQL identity.
 archived=json.load(open(ROOT/'real_ce_benchmark/results.json'))['rows'];stats=run/'stats/flat_reimplementation_grouped/result.json';matched=[]
 if stats.exists():
  fresh=json.load(open(stats))
  for r in fresh['rows']:
   o=archived[r['index']];value=o.get('archived_estimates',{}).get('flat')
   if value is not None and r['estimate'] is not None and r['truth']==o['truth']:
    matched.append(dict(index=r['index'],truth=r['truth'],archived_estimate=value,new_median_estimate=r['estimate'],archived_qerror=max(max(value,1)/max(r['truth'],1),max(r['truth'],1)/max(value,1)),new_qerror=r['qerror']))
 save_json(run/'archived_flat_stats_comparison.json',dict(note='Archived single estimates, not three-run medians; accuracy only. No original runtime/state/training parity claim. Not used in model fitting.',matched_queries=len(matched),rows=matched,archived_q50_q95=[float(np.quantile([r['archived_qerror'] for r in matched],p)) for p in [.5,.95]] if matched else [],new_q50_q95=[float(np.quantile([r['new_qerror'] for r in matched],p)) for p in [.5,.95]] if matched else []))
 status='needs_attention' if issues else ('completed_with_coverage_gaps' if gaps else 'passed')
 result=dict(status=status,completed_utc=datetime.now(timezone.utc).isoformat(),datasets=len(cells),queries=sum(c['queries'] for c in cells),successful_ce_queries=sum(c['ce_coverage'] for c in cells),successful_e2e_queries=sum(c['e2e_coverage'] for c in cells),successful_execution_samples=sum(c['successful_execution_samples'] for c in cells),issues=issues,coverage_gaps=gaps,accuracy_aggregation='median_of_three_estimates',original_author_implementation=False,results=cells,comparisons_to_previous_cohort=comparisons,previous_cohort_intact=previous_intact,model_sha256=allhashes,implementation_hashes=fingerprints)
 save_json(run/'completion_audit.json',result)
 with (run/'metrics.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=list(cells[0]) if cells else ['dataset']);w.writeheader();w.writerows(cells)
 if len(cells)==7:
  oldrows=list(csv.DictReader((prior/'metrics.csv').open()));fields=['dataset','method','ce_coverage','e2e_coverage','q50','q95','ce_median_ms','e2e_mean_ms','preprocessing_seconds','state_bytes','result']
  with (run/'combined_metrics.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore');w.writeheader();w.writerows(oldrows);w.writerows(cells)
 p=run/'report.md'
 with p.open('a') as f:
  f.write('\n## Final audit and interpretation\n\n'+f"Audit status: **{status}**. {len(cells)}/7 datasets; {result['successful_ce_queries']}/{result['queries']} successful CE queries, {result['successful_e2e_queries']} queries with three successful executions, and {result['successful_execution_samples']} successful execution samples. See completion_audit.json for every failure and check. Previous cohort artifacts unchanged: {all(previous_intact.values())}.\n\n")
  f.write('This is an independent FLAT variant, not parity-validated original FLAT. Correlation-based template groups, bounded conditional grids and sparse empirical leaves can produce materially different accuracy, model size and runtimes. Do not attribute discrepancies to the original published method. The 100,000 training rows are join samples per model, not per-query answer samples. Preprocessing_seconds sums fresh model construction (sampling, degrees, density/scattering fitting); structural-template selection and serialization overhead are separately reflected in current_build_or_reload_wall_seconds in raw results.\n\n')
  if matched:
   a=json.load(open(run/'archived_flat_stats_comparison.json'));f.write(f"On {len(matched)} matched STATS queries with archived author estimates, archived q50/q95 = {a['archived_q50_q95'][0]:.4g}/{a['archived_q50_q95'][1]:.4g}; reconstruction q50/q95 = {a['new_q50_q95'][0]:.4g}/{a['new_q50_q95'][1]:.4g}. This comparison uses archived single estimates against fresh median estimates and does not establish implementation parity. These archived values were not used in model construction.\n\n")
  f.write('combined_metrics.csv appends this separately labelled method to the 70-cell median-accuracy cohort without modifying that cohort. Ratios to Block/WA/CC are in completion_audit.json; differing accuracy is expected between distinct estimators and is not an implementation-parity test. Timing comparisons with only three repetitions are descriptive.\n')
 print(json.dumps({k:result[k] for k in ['status','datasets','queries','successful_ce_queries','successful_execution_samples','issues']},indent=2))
 return result
if __name__=='__main__':audit(Path(sys.argv[1]).resolve())
