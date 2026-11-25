"""Prefer original pipelines; fill missing combinations with labelled older adaptations."""
import hashlib
import json
import math
import statistics
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'full_scale_benchmark/results'
OUT = ROOT / 'output/pdf'
METHODS = ('ours','factorjoin','bayescard','duckdb','deepdb','deepdb_interpreted','flat','sumrdf','price','wanderjoin','lpbound')
NAMES = dict(zip(METHODS, ('Ours (C++)','FactorJoin','BayesCard','DuckDB','DeepDB (C++)','DeepDB (Python)','FLAT','SumRDF','PRICE','Wander Join (XDB)','LpBound')))
NAMES['deepdb_relationship']='DeepDB (relationship)'
DATASETS = [('stats','STATS-CEB',146),('imdb_1pct',r'IMDb 1\%',70),('imdb_full','Full IMDb / JOB-light',70),('financial','Financial',106),('tpch_0.01','TPC-H SF 0.01',53),('tpch_0.1','TPC-H SF 0.1',53),('tpcds','TPC-DS SF 1',120)]
RUNS = ['xdb_stats_ceb_full_20261105','serial_original_comparison_20261105','xdb_other_datasets_20261105','lpbound_common_integer_sql_20261105','deepdb_original_interpreted_common_20261105']
PRICE = ['price_original_checkpoint_20261105/verified_common_full_queries.json','price_statistics_stats_20261105/checkpoint_evaluation/verified_common_full_queries.json']
NOTES = {
 'stats':'All 146 official STATS-CEB queries are included. FactorJoin and LpBound use their original STATS pipelines. The corrected LpBound serializer completes all optimizer subqueries without changing full-query estimates. PRICE uses rebuilt statistics but cached PostgreSQL inputs; only its accuracy enters this comparison.',
 'imdb_full':'The full six-table database and all 70 JOB-light queries are evaluated. Original BayesCard and both DeepDB inference variants complete CE and E2E. DeepDB variants retain their own predictions and timings. PRICE reuses published statistics; seven published truth labels differ slightly from this database snapshot, although SQL equivalence is verified.',
 'imdb_1pct':r'This is the existing 1\% IMDb database with 70 queries. The validated comparison covers C++, DuckDB and original XDB. Earlier learned-baseline adaptations fill the otherwise missing rows and are marked $^{\dagger}$.',
 'financial':'All 106 queries complete. XDB has lower median and P95 q-error at a 100 ms walk budget, while our estimator has much lower online latency. Learned-baseline extensions have not been validated as original pipelines.',
 'tpch_0.01':'These are 53 filtered COUNT-join queries at SF 0.01, not the full TPC-H analytical suite. Both our method and XDB are close to exact; XDB has slightly lower all-query median and P95 q-error at much higher online cost.',
 'tpch_0.1':'The same 53-query COUNT-join workload is evaluated at SF 0.1. XDB has a slightly lower median q-error; our P95 is slightly lower before rounding. These small accuracy differences do not establish a stable ranking across random seeds.',
 'tpcds':'All 120 filtered COUNT-join queries at SF 1 complete. This is not the full TPC-DS analytical suite. Our method has lower median and P95 q-error than XDB and DuckDB in this run; E2E time remains close to DuckDB.'}

def num(x):
 if x is None:return '--'
 if abs(x)>=100000:
  a,b=f'{x:.2e}'.split('e');return rf'${a}\times10^{{{int(b)}}}$'
 return f'{x:.3f}'

def executions(d):
 if d.get('track')=='original_shared_duckdb':
  from reproduction.price_policy import query_times
  return query_times(d)
 return {r['index']:statistics.median(x['total_seconds'] for x in r['end_to_end']) for r in d['rows'] if len(r.get('end_to_end',[]))==d['configuration']['execution_repeats'] and all(x['status']=='ok' for x in r['end_to_end'])}

def load(roots, nested=False):
 records={}
 for root in roots:
  paths=set((RESULTS/root).glob('*/*/result.json'))
  if nested:paths|=set((RESULTS/root).glob('*/*/*/result.json'))
  for p in sorted(paths):
   d=json.loads(p.read_text());m=d['method']
   if m=='deepdb' and 'interpreted inference' in d.get('metrics',{}).get('implementation',''):m='deepdb_interpreted'
   d['_path']=str(p.relative_to(ROOT));d['_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
   records[d['dataset'],m]=d
 return records

def metrics(d,m):
 s=d['summary'];a=d['metrics'];t=executions(d)
 prep=a.get('adapter_build_wall_seconds') if m=='ours' else a.get('preprocessing_seconds')
 if m=='duckdb':prep=None
 state=a.get('serialized_state_bytes')
 return [str(s['succeeded']),num(s['median_estimation_ms']),num(prep)+(r'$^{*}$' if m=='bayescard' and prep is not None else ''),num(state/2**20 if state is not None else None),num(s['median_qerror']),num(s['p95_qerror']),str(len(t)),num(1000*statistics.mean(t.values()) if t else None)]

def table(caption,label,cols,header,rows):
 return [r'\begin{table}[ht]',r'\centering\small',r'\setlength{\tabcolsep}{3pt}',r'\setlength{\belowcaptionskip}{4pt}',rf'\caption{{{caption}}}',rf'\label{{{label}}}',rf'\begin{{tabular}}{{{cols}}}',r'\toprule',header+r' \\',r'\midrule',*rows,r'\bottomrule',r'\end{tabular}',r'\end{table}']

def main():
 records=load(RUNS,True)
 old=load(json.loads((RESULTS/'report_inputs.json').read_text())+['stats_ceb_20261104'])
 price={}
 for name in PRICE:
  p=RESULTS/name
  for dataset,d in json.loads(p.read_text())['datasets'].items():
   d['_path']=str(p.relative_to(ROOT));d['_sha256']=hashlib.sha256(p.read_bytes()).hexdigest();price['imdb_full' if dataset=='imdb' else dataset]=d
 lines=[r'\clearpage',r'\onecolumn',r'\section{Experimental Results}',r'\label{sec:baseline-experiments}',r'\begingroup\small\linespread{0.96}\selectfont',r'\input{block_point_experiment_protocol.tex}',r'\par\endgroup']
 manifest=[]
 for ds,title,total in DATASETS:
  lines += [r'\clearpage',rf'\subsection{{{title}}}',rf'\label{{sec:results-{ds}}}',NOTES[ds]]
  rows=[];speeds=[];held=[];ours=records[ds,'ours'];ot=executions(ours)
  for m in METHODS:
   if m=='deepdb_interpreted' and (ds,m) not in records:continue
   d=records.get((ds,m));name=NAMES[m]
   if d:
    assert d['status']=='complete',(ds,m,d['status'])
    assert d['workload_sha256']==ours['workload_sha256'],(ds,m,'workload mismatch')
    rows.append(' & '.join([name,*metrics(d,m)])+r' \\')
    manifest.append(dict(dataset=ds,method=m,track='validated',source=d['_path'],sha256=d['_sha256']))
    et=executions(d);ids=sorted(ot.keys()&et.keys())
    if m!='ours':
     ratios=[et[i]/ot[i] for i in ids];vals=[statistics.mean(ratios),math.exp(statistics.mean(map(math.log,ratios))),*np.quantile(ratios,[.5,.95,.99])]
     speeds.append(' & '.join([name,str(len(ids)),*map(num,vals)])+r' \\')
    q=[r['qerror'] for r in d['rows'] if r['index']%2 and r.get('estimate') is not None]
    held.append(' & '.join([name,str(len(q)),*map(num,np.quantile(q,[.5,.95]))])+r' \\')
   elif m=='price' and ds in price:
    d=price[ds];q=d['qerror_quantiles_common_clamp_one'];rows.append(' & '.join([name,str(d['queries']),'--','--','--',num(q['0.5']),num(q['0.95']),'--','--'])+r' \\')
    manifest.append(dict(dataset=ds,method=m,track='accuracy_only_cached_pg',source=d['_path'],sha256=d['_sha256']))
   elif (ds,m) in old and old[ds,m]['summary']['succeeded']:
    d=old[ds,m]
    reference={r['index']:(r['sql'],r['truth']) for r in ours['rows']}
    assert all(reference[r['index']]==(r['sql'],r['truth']) for r in d['rows']),(ds,m,'legacy workload mismatch')
    name=('DeepDB' if m=='deepdb' else NAMES[m])+r'$^{\dagger}$'
    vals=metrics(d,m);vals[2]=vals[2].replace(r'$^{*}$','')
    rows.append(' & '.join([name,*vals])+r' \\')
    manifest.append(dict(dataset=ds,method=m,track='older_adapted_fallback',source=d['_path'],sha256=d['_sha256']))
    q=[r['qerror'] for r in d['rows'] if r['index']%2 and r.get('estimate') is not None]
    if q:held.append(' & '.join([name,str(len(q)),*map(num,np.quantile(q,[.5,.95]))])+r' \\')
   else:
    reason='artifact unavailable' if m=='flat' else 'filter integration incomplete' if m=='sumrdf' else 'original pipeline not validated'
    rows.append(name+rf' & \multicolumn{{8}}{{l}}{{\textit{{{reason}}}}} \\')
  lines+=table(f'{title}: five metrics. Coverage is out of {total}; lower metric values are preferable. Missing measurements are not zero.',f'tab:metrics-{ds}','lrrrrrrrr',r'Method & CE cov. & CE (ms) & Prep. (s) & State (MiB) & $q_{50}$ & $q_{95}$ & E2E cov. & E2E mean (ms)',rows)
  lines[-1:-1] = [r'\par\smallskip\begin{minipage}{\linewidth}\small', r'\noindent\textbf{Special note ($^{\dagger}$).} Marked rows reuse our earlier adapted implementation because an original pipeline has not been validated for this combination. All five metrics in a marked row come from that earlier run; CE and E2E statistics cover only successful queries. These are not faithful original-system reproductions or new measurements. Timing protocols differ across cohorts, so adapted rows are excluded from the paired speed-up table below. See Section~\ref{sec:exploratory-baselines}.', r'\end{minipage}']
  lines+=table(f'{title}: paired per-query E2E speed-ups (baseline/ours). Values above one favor ours. A/G denote arithmetic/geometric mean.',f'tab:speed-{ds}','lrrrrrr',r'Baseline & Matched $n$ & A-mean & G-mean & Median & P95 & P99',speeds)
  lines+=table(f'{title}: odd-index held-out queries; shared predicate templates may remain.',f'tab:heldout-{ds}','lrrr',r'Method & CE coverage & $q_{50}$ & $q_{95}$',held)
 lines += [r'\clearpage',r'\subsection{Notes on Restored Adapted Results}',r'\label{sec:exploratory-baselines}',r'The $^{\dagger}$ rows in the dataset tables restore the earlier evaluation for combinations without a validated original-pipeline replacement. Source selection follows the previous evidence manifest, not the smallest observed error. Learned adapters generally used 100,000 sampled rows per relationship and custom schema/ensemble handling; PRICE used adapted features; SumRDF used a relational-to-RDF extension. DeepDB adapted rows are not labelled as generated C++ inference. Their saved SQL and ground-truth counts match the corresponding current workload, including all 146 STATS-CEB query instances; unsupported instances remain visible through coverage. Repetitions, timeouts and timing environments differ from the newer runs. Therefore the restored results describe our integrations, not an inherent limitation or verified performance of the original systems. No cross-cohort E2E speed-up is computed. Original PRICE accuracy-only rows remain unchanged rather than mixing their predictions with adapted timing measurements. FLAT and combinations with no successful prior estimates remain unavailable.']
 lines += [r'\clearpage',r'\twocolumn',r'\input{block_point_results_discussion.tex}']
 (OUT/'block_point_baseline_results.tex').write_text('\n'.join(lines)+'\n')
 (RESULTS/'paper_table_sources.json').write_text(json.dumps({'selection_rule':'Prefer validated original pipelines; fill otherwise missing combinations with explicitly marked earlier adaptations; keep each row source-matched; no cross-cohort speedups or accuracy-based cherry-picking.','records':manifest},indent=2)+'\n')
 print('Generated tables with',len(manifest),'explicit source selections')
if __name__=='__main__':main()
