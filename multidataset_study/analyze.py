from pathlib import Path
import json,numpy as np,hashlib,csv
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
R=Path(__file__).resolve().parent;F=R/'figures';F.mkdir(exist_ok=True)
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'figure.constrained_layout.use':True,'pdf.fonttype':42})
paths=[R/'imdb_1pct_results.json',R/'tpch_0.01_results.json',R/'tpch_0.1_results.json']
S=[];raw=[]
def stats(rr,truth):
 valid=[r for r in rr if r.get('estimate') is not None];positive=[r for r in valid if truth[r['query']]>0];zeros=[r for r in valid if truth[r['query']]==0]
 q=[max(max(1,r['estimate'])/truth[r['query']],truth[r['query']]/max(1,r['estimate'])) for r in positive]
 return dict(available=len(valid),positive=len(positive),q50=float(np.median(q)),q95=float(np.quantile(q,.95)),qmax=float(max(q)),within50=sum(abs(r['estimate']-truth[r['query']])<=.5*truth[r['query']] for r in positive),false_zero=sum(r['estimate']==0 for r in positive),empty=len(zeros),false_positive=sum(r['estimate']>0 for r in zeros),median_ms=1e3*float(np.median([r['seconds'] for r in valid if r.get('seconds') is not None])) if any(r.get('seconds') is not None for r in valid) else None)
for path in paths:
 d=json.loads(path.read_text());truth={r['query']:r['truth'] for r in d['queries']};native=[dict(query=q['query'],estimate=q['native_estimate']) for q in d['queries']]
 row={'dataset':d['dataset'],'queries':len(truth),'empty':sum(v==0 for v in truth.values()),'table_rows':d['table_rows'],'load_seconds':d['load_seconds'],'configs':[],'native':stats(native,truth)}
 for c in d['configs']:
  v={k:c[k] for k in ['K','budget','kind','seed']};v.update(stats(c['rows'],truth));v['payload_bytes']=sum(x['dataframe_bytes'] for x in c['samples'].values());row['configs'].append(v)
  for r in c['rows']:raw.append(dict(dataset=d['dataset'],K=c['K'],kind=c['kind'],budget=c['budget'],seed=c['seed'],query=r['query'],truth=truth[r['query']],estimate=r['estimate'],seconds=r['seconds'],error=r['error']))
  if c['K']==256 and c['kind']=='uniform':
   ar=[dict(query=r['query'],estimate=r['actual_key_estimate'],seconds=r['actual_key_seconds']) for r in c['rows']];v={k:c[k] for k in ['K','budget','seed']};v['kind']='actual_key';v.update(stats(ar,truth));row['configs'].append(v)
 S.append(row)
(R/'summary.json').write_text(json.dumps(S,indent=2))
with (R/'per_query.csv').open('w') as f:w=csv.DictWriter(f,fieldnames=list(raw[0]));w.writeheader();w.writerows(raw)
fig,axes=plt.subplots(1,3,figsize=(11,3.4));names=['IMDb 1%','TPC-H data SF .01','TPC-H data SF .1'];colors={'uniform':'#d37a22','stratified':'#167e88','actual_key':'#795493'}
for ax,d,name in zip(axes,S,names):
 for kind in ['uniform','stratified','actual_key']:
  rr=[r for r in d['configs'] if r['K']==256 and r['kind']==kind]
  ax.plot([2048,8192],[np.median([r['q95'] for r in rr if r['budget']==b]) for b in [2048,8192]],marker='o',label=kind,color=colors[kind])
  for b in [2048,8192]:ax.scatter([b]*3,[r['q95'] for r in rr if r['budget']==b],color=colors[kind],alpha=.35,s=15)
 ax.axhline(d['native']['q95'],color='black',linestyle=':',label='DuckDB');ax.set(xscale='log',yscale='log',xlabel='Nominal cap per table',title=name);ax.grid(alpha=.2)
axes[0].set_ylabel('p95 q-error (positive counts only)');axes[-1].legend(fontsize=7);plt.savefig(F/'multidataset_accuracy.pdf');plt.close()
fig,axes=plt.subplots(1,3,figsize=(11,3.4))
for ax,d,name in zip(axes,S,names):
 for kind in ['uniform','stratified']:
  for K,style in [(64,'--'),(256,'-')]:
   rr=[r for r in d['configs'] if r['K']==K and r['kind']==kind]
   ax.plot([np.median([r['payload_bytes'] for r in rr if r['budget']==b])/1e6 for b in [2048,8192]],[np.median([r['q50'] for r in rr if r['budget']==b]) for b in [2048,8192]],style,marker='o',label=f'{kind}, K={K}',color=colors[kind])
 ax.set(xscale='log',yscale='log',xlabel='Sample DataFrame payload (MB)',title=name);ax.grid(alpha=.2)
axes[0].set_ylabel('Median q-error (positive counts only)');axes[-1].legend(fontsize=7);plt.savefig(F/'multidataset_memory.pdf');plt.close()
def tab(head,rows,caption):return '\\begin{table}[htbp]\\centering\\footnotesize\\setlength{\\tabcolsep}{4pt}\n\\begin{tabular}{@{}'+'l'*len(head)+'@{}}\\toprule\n'+' & '.join(head)+r'\\\midrule'+'\n'+'\n'.join(' & '.join(str(x).replace('%',r'\%') for x in r)+r'\\' for r in rows)+'\n\\bottomrule\\end{tabular}\n\\caption{'+caption+'}\\end{table}\n'
def ran(rr,k):
 a=[r[k] for r in rr];return f'{min(a):.3f}--{max(a):.3f}' if len(a)>1 else f'{a[0]:.3f}'
text=r'''\subsection{Extension to reduced IMDb and TPC-H-generated data}
\label{sec:multidataset}
This follow-up tests whether the STATS observations persist on additional
data. The coverage below is precise: it is a pilot, not full IMDb-JOB or an
official TPC-H benchmark. None of the additional queries or configurations
was selected by its measured accuracy. The estimator is a generic SQL
implementation of the same block-count model, rather than the STATS-specific
NumPy inference engine. Consequently cross-engine timing ratios are not
meaningful; this extension emphasizes accuracy and coverage.

\paragraph{Data and coverage.}
For IMDb we download the historical JOB database archive from CWI, then
retain movie IDs satisfying a fixed 32-bit multiplicative hash modulo 100.
The same rule applies to title IDs and movie foreign keys in all six
JOB-light tables. This gives an approximately 1\% movie-level subdatabase,
not independent row samples: all retained movies keep their associated
rows. We project to the numeric attributes used by the 70 published
JOB-light SQL queries. We execute all 70 query definitions and recompute
truth on the reduced database; original full-IMDb cardinalities are never
reused. This downscaling changes selectivities and creates empty results,
so it cannot replace full-data JOB-light evaluation.

For the analytical pilot, DuckDB's TPC-H extension generates data at scale
factors 0.01 and 0.1. Five custom join-count templates cover orders--lineitem,
customer--orders, customer--orders--lineitem, supplier--partsupp, and
nation--customer--orders. Predicates select dates, quantities, discounts,
market segments, balances, availability, and regions. A fixed parameter
expansion initially produced 60 statements; removing identical SQL yields
53 unique queries per scale. The reduction is independent of results.
These are full-join tuple counts over TPC-H-generated tables, not the 22
standard TPC-H queries, an official TPC metric, or a compliance claim.

All truths are freshly computed by exact grouped-frequency SQL. Direct SQL
COUNT agrees on the first five queries of each dataset; this covers all five
analytical templates, but only five of the 70 IMDb queries. Every inference
configuration is retained, including failures. Degree classes use unfiltered
data, $K\in\{64,256\}$, and $K/4$ heavy singletons. Samples have nominal caps
2048 and 8192 per table, with uniform or join-class-stratified allocation and
seeds 17, 29, and 43. This stratification uses key classes only, unlike the
additional categorical strata in the earlier STATS study. Equal nominal caps
do not imply equal actual memory. Full-data block estimates form a model-bias
control; actual-key estimates use the identical uniform samples.
'''
text+=tab(['Dataset','Unique queries','Empty results','Rows across used tables'],[[name,d['queries'],d['empty'],f"{sum(d['table_rows'].values()):,}"] for d,name in zip(S,names)],'Additional-dataset coverage. Empty results remain in evaluation and are reported separately from positive-count q-error.')
rows=[]
for d,name in zip(S,names):
 for kind,lab,b in [('full','Full block',None),('uniform','Uniform block',8192),('stratified','Stratified block',8192),('actual_key','Actual-key sample',8192)]:
  rr=[r for r in d['configs'] if r['K']==256 and r['kind']==kind and r['budget']==b];rows.append([name,lab,ran(rr,'q50'),ran(rr,'q95')])
 rows.append([name,'DuckDB',f"{d['native']['q50']:.3f}",f"{d['native']['q95']:.3f}"])
text+=tab(['Dataset','Method','Median q-error','p95 q-error'],rows,'Positive-count queries only; ranges span three sample seeds. Fixed 256-class configuration, nominal sample cap 8192. Fresh external baseline runs are reported in the following comparison.')
for name,caption in [('multidataset_accuracy','Sample-budget and method sensitivity on additional datasets. Points show seeds; lines show seed medians. Actual-key estimates use the same uniform samples as the block control.'),('multidataset_memory','Accuracy against actual retained sample DataFrame payload. Payload excludes shared mappings, Python overhead beyond pandas accounting, and DuckDB copies; it is not peak RSS.')]:text+='\\begin{figure}[htbp]\\centering\\includegraphics[width=\\linewidth]{figures/'+name+'.pdf}\\caption{'+caption+'}\\end{figure}\n'
rows=[]
for d,name in zip(S,names):
 for kind,lab in [('stratified','Stratified block'),('actual_key','Actual-key sample')]:
  rr=[r for r in d['configs'] if r['K']==256 and r['kind']==kind and r['budget']==8192]
  rows.append([name,lab,str(d['empty']),str(min(r['false_positive'] for r in rr))+'--'+str(max(r['false_positive'] for r in rr)),str(min(r['false_zero'] for r in rr))+'--'+str(max(r['false_zero'] for r in rr))])
text+=tab(['Dataset','Method','True zeros','Positive on zero','Zero on positive'],rows,'Zero-case audit over three seeds. These counts are kept separate from q-error; a floored metric would hide the distinction.')
text+=r'''\paragraph{Interpretation of the new results.}
On reduced IMDb, the 256-class full-data block model has median q-error
1.139 and p95 2.072 on the 62 nonempty queries. At cap 8192, stratified
variants have median q-error 1.234--1.275 and p95 2.707--7.161. This is
encouraging evidence that useful point estimates are not confined to STATS,
although it is a reduced database; fresh learned-system comparisons follow below.
Actual-key uniform samples miss 7--11 nonempty results across seeds at the
same cap; the stratified block variants miss 0--1. The latter comparison
changes both sampling and representation, so the uniform-block control in
the figure is needed to isolate smoothing itself.

The exact-block model assigns positive mass to one empty IMDb query even
without sampling. Thus its false positive is model bias, not simply a lack
of sampled rows. Sampling sometimes suppresses that prediction accidentally;
the resulting zero is not evidence that the model's correlation error has
been repaired. This reinforces the need to evaluate both empty and rare
positive results explicitly.

The selected analytical queries are much easier: full-data p95 q-errors
are approximately 1.013 and 1.004 at the two scales. The stratified sampled
variants also remain accurate. This demonstrates functional portability and
some scale stability on these templates, but it is not a hard correlation
stress test or evidence of a general advantage over learned estimators.
Further analytical evaluation should introduce richer template coverage and
controlled correlations while keeping this easy regime as a reference.

\paragraph{Limits of this extension.}
This is neither a held-out generalization study nor a cross-dataset learned
model: per-database partitions and samples are constructed anew. Fresh adapted FactorJoin and BayesCard comparisons are presented below;
the earlier STATS results are not extrapolated to these datasets. Raw inference timings are
warm SQL component measurements; data acquisition and preparation occurred
in the same shared environment, so timings are diagnostic only. The next
step is full IMDb data with independently validated external baselines and
a richer analytical workload, followed by genuinely unseen query templates.

\paragraph{Acquisition and reproduction.}
The artifact records the CWI archive URL and checksum, reduced numeric-table
checksums, query SQL and checksum, generator scale factors, engine version,
all predictions, and exact counts. The preparation script defaults to
modulus 100; modulus 1 retains the full movie domain for a later server run.
Generating the full dataset or larger analytical scales is an explicit
choice. The default portable pilot reuses the included reduced numeric data.
'''
(R/'results_section.tex').write_text(text)
print(json.dumps([{'dataset':d['dataset'],'queries':d['queries'],'zero':d['empty'],'full_q95':next(r['q95'] for r in d['configs'] if r['K']==256 and r['kind']=='full')} for d in S],indent=2))
