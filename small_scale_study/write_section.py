from pathlib import Path
import json,numpy as np
R=Path(__file__).resolve().parent;S=json.loads((R/'summary.json').read_text());P=json.loads((R/'points.json').read_text())
def table(headers,rows,caption,label):
 return '\\begin{table}[htbp]\n\\centering\\small\n\\begin{tabular}{@{}'+('l'+'r'*(len(headers)-1))+'@{}}\\toprule\n'+' & '.join(headers)+r'\\\midrule'+'\n'+'\n'.join(' & '.join(map(str,r))+r'\\' for r in rows)+'\n\\bottomrule\\end{tabular}\n\\caption{'+caption+'}\\label{'+label+'}\n\\end{table}\n'
def fig(name,caption):return '\\begin{figure}[htbp]\\centering\n\\includegraphics[width=\\linewidth]{figures/'+name+'.pdf}\n\\caption{'+caption+'}\\label{fig:'+name+'}\\end{figure}\n'
def rangeval(rr,key,d=3):
 a=[r[key] for r in rr];return f'{min(a):.{d}f}--{max(a):.{d}f}' if len(a)>1 else f'{a[0]:.{d}f}'
text=r'''\section{Experimental evaluation: small-scale preview}
\label{sec:pilotpreview}
\textbf{Status and purpose.} This section is a populated preview of the planned
conference evaluation, based on new small-scale runs. All plotted numerical
results were measured; none are projected large-scale outcomes. Point
estimation is a primary evaluation objective. Certification is evaluated
separately, including a new indexed implementation that actually restricts
exactification to selected blocks. The final subsection specifies experiments
that remain unexecuted. These pilots are not a claim of state-of-the-art
superiority or a completed conference evaluation.

\subsection{Research questions and protocol}
We ask whether block estimates are accurate at low online cost; whether block
smoothing helps relative to actual-key sample joins; whether relational
structure improves partitions and certificates; and whether genuine selective
certification beats exact counting using the same indexes.

The real-data workload comprises 146 STATS queries, including 89 single-key
stars and 57 queries with two shared key variables. Recorded exact truths
come from the preceding audited study; this pilot does not freshly execute
all 146 exact counts. We use the same SQL and simplified CSV data. Estimates
count SQL tuples with multiplicities. All real counts are positive. Samples
use seeds 17, 29, and 43. Shared partitions have $K\in\{64,256\}$ classes,
with $K/4$ heavy singleton keys and degree-ranked tail groups. Sample caps
are 1024, 8192, and 32768 rows per table. These settings were chosen before
these runs, but the workload informed earlier method development: this is
not held-out validation.

All timing runs are sequential on the available shared Linux environment,
with numerical-library and DuckDB thread counts fixed to one. For real-data
inference, one warm-up is followed by three repetitions; we record their
median. Queries are precompiled for our estimator. FactorJoin parses its SQL
inside the timed call; DuckDB's EXPLAIN includes planning. Thus these are
component diagnostics, not an equal-interface end-to-end comparison. They
must not be combined with laptop or future cloud timings. Three-seed ranges
are descriptive ranges, not confidence intervals. Q-error floors predictions
at one; relative error uses the original prediction.

The following evidence inventory keeps the experimental scopes explicit.
'''
text+=table(['Study','Configurations','Queries/instances'],[['Real block/sample sweep','47','146 or 89 per configuration'],['FactorJoin inference','1 existing model','146'],['Native DuckDB EXPLAIN','1 analyzed load','146'],['Indexed synthetic stars','72','20 predicate combinations each'],['Structural cycle study','48 instances','528 partition evaluations']], 'Inventory of the initial small-scale experiments; the later multi-dataset subsection adds three dataset/scale settings. The 47 real configurations include nine actual-key controls on stars only. Synthetic indexed configurations each evaluate two tolerances; repeated timings are not independent queries.','tab:inventory')
text+=r'''\subsection{Point-estimation accuracy and inference cost}
Table~\ref{tab:points} uses all 146 queries. Sampled configurations use a
nominal cap of 8192 rows per table and $K=256$. FactorJoin inference is newly
timed using the previously trained seed-zero greedy/200 model, not retrained
in this pilot. It uses the pinned upstream commit and Python 3.9 environment
from the preceding experiment. All 146 predictions agree with that preceding
run within relative tolerance $10^{-10}$. Our models use Python 3.12.
The full-data block variant scans full arrays at inference and is an accuracy
ablation, not a lightweight synopsis. Baseline budgets are not equalized.
'''
rr=[]
for kind,label,b in [('full','Full-data block',None),('uniform','Uniform block',8192),('stratified_types','Stratified block',8192)]:
 cc=[r for r in S['points'] if r['K']==256 and r['kind']==kind and r['budget']==b]
 rr.append([label,rangeval(cc,'q50'),rangeval(cc,'q95'),rangeval(cc,'median_ms'),rangeval(cc,'within50',0)])
for key,name in [('factorjoin','FactorJoin'),('duckdb','DuckDB')]:
 c=S[key];rr.append([name,f"{c['q50']:.3f}",f"{c['q95']:.3f}",f"{c['median_ms']:.3f}",str(c['within50'])])
text+=table(['Method','Median q-error','p95 q-error','Median ms','Within 50\%'],rr,'All 146 STATS queries. Sampled rows report ranges across three seeds; the success column has denominator 146. Latencies have different parsing/planning boundaries and are diagnostic only.','tab:points')
text+=fig('accuracy_latency','Measured accuracy--latency trade-offs across sample caps and partition sizes. Faint points show individual seeds; connected points summarize seeds. FactorJoin is one configuration, not a tuned frontier.')
text+=fig('accuracy_cdf','Error distributions on all 146 queries. Sampled curves use the preselected representative seed 17, cap 8192, and 256 classes. All three seeds are retained in Table~\ref{tab:points}.')
text+=r'''The stratified estimates have substantially smaller median and tail errors
than the tested FactorJoin configuration in this workload. This supports
further comparative evaluation; it does not validate every baseline setting
or prove that certification is responsible for the gain. The point-estimation
pipeline in this subsection does not use the structural error bounds.
Increasing sample size does not guarantee monotone error improvement for each
seed, because sampling error and within-block model bias can offset each other.

\subsection{Does smoothing help? A same-sample control}
We isolate smoothing using exactly the same uniform samples and inclusion
weights. The control joins sampled rows on actual keys; the block variant
replaces actual-key matching by shared classes. The comparison is restricted
to the same 89 single-key stars. Actual-key aggregation includes its own
per-query grouping cost. This is a stronger control than comparing unrelated
sampling budgets or independently drawn samples.
'''
text+=fig('smoothing_control','Same-sample smoothing control on 89 stars. Points show seeds; lines show seed medians. At small samples actual-key matching often misses nonempty results; larger samples can substantially improve it. The block estimator introduces bias in exchange for mitigating these missed matches.')
text+=r'''\subsection{Preparation and storage}
Figure~\ref{fig:preparation} records sample-array payload and sampling time.
Payload includes retained columns, class labels, and weights, but excludes
Python object overhead and shared domain maps. Stratified allocation may
leave budget unused, so nominal cap is not actual memory equivalence. The
raw results contain actual row counts per table, preparation times for the
shared partitions, and every configuration's sample payload. No peak-RSS or
maintenance-cost measurement is claimed.
'''
text+=fig('preparation','Sample payload and construction cost at 256 classes; median across three seeds. The shared full-table loading and partition construction are additional costs, recorded separately in the raw data.')
rr=[]
for kind,name in [('uniform','Uniform'),('stratified_types','Stratified')]:
 for b in [1024,8192,32768]:
  cc=[r for r in S['points'] if r['K']==256 and r['kind']==kind and r['budget']==b]
  rr.append([name,b,int(np.median([c['actual_sample_rows'] for c in cc])),f"{np.median([c['bytes'] for c in cc])/1e6:.3f}"])
text+=table(['Sampling','Cap/table','Actual total rows','Payload MB'],rr,'Actual resource use, aggregated over eight tables. Medians across three seeds; the allocation is deterministic in size for these settings.','tab:payload')
text+=r'''\subsection{Regularity and partition selection: a mechanism study}
We rerun the small dense cycle experiment using domains of 64 and 128 values,
triangle and four-cycle queries, and three fixed seeds. Four families cover
perfect communities, regular noisy communities, regular structure-free
controls, and IID relations. In the regular families all row and column
degrees are identical; degrees alone therefore cannot identify communities.
Spectral-fit splitting uses residual directions and relation reconstruction
energy, not query truths. Degree and random partitions use the same class
count. This is a data-adaptive mechanism experiment, not evidence of
workload-trained generalization or large-scale construction efficiency.

For each partition we compute boundary and cycle-spectral certificates and
retain their minimum. The cycle calculation uses dense exact SVD norms in
floating point. The code also computes probe-based diagnostics, but these
are not used in the table's deterministic-certificate column. Construction
timings include those diagnostics and cannot isolate production SVD cost.
'''
text+=fig('structural','Two-class partitions: point-estimation error and 50\% certification, aggregated over two domain sizes, two cycle lengths, and three seeds per family. Structure-aware partitions can recover correlations invisible to degrees; the IID control shows no universal point-error improvement.')
rr=[]
for family in ['perfect_community','regular_community','regular_null','iid']:
 c=next(r for r in S['cycles'] if r['family']==family and r['method']=='spectral_fit')
 rr.append([family.replace('_',' '),f"{c['relative_error']:.5f}",f"{c['boundary50']}/12",f"{c['cert50']}/12"])
text+=table(['Spectral-fit family','Median relative error','Boundary 50\%','Combined 50\%'],rr,'Same partition, different certificates: this separates the contribution of partition selection from that of spectral certification. Domain sizes are intentionally small.','tab:spectral')
text+=r'''\subsection{Genuine indexed certification versus exact counting}
The previous STATS refinement study replayed selective work after computing
all factors. We now implement actual selected-block access on synthetic
three-atom stars. This is a separate, deliberately restricted analytical
mode with a finite predicate vocabulary, not a general predicate synopsis.

Each atom has eight category-prefix predicates. Offline, we build per-key
count arrays for each prefix and per-block means, maxima, and centered
absolute deviations. These are relation-local indexes, independent of the
random combinations subsequently queried. Twenty predicate combinations per
seed choose one prefix per atom. All possible atom-local predicates are
indexed, but joint query results are not stored. Domains have 2048, 16384,
or 131072 keys, partitions have 32 or 128 contiguous classes, and seeds are
17, 29, and 43. These partitions are supplied by the generator's coordinate
order; their discovery is not evaluated here.

The smooth family has piecewise-constant expected category counts plus
Bernoulli perturbations, so it is not exactly a block model. The mixed family
replaces the final eighth of the domain with heterogeneous counts. The
heterogeneous family uses lognormal rates and Poisson counts throughout.
The rare-overlap family gives atoms mostly disjoint supports with small
independently generated overlap. These are controlled synthetic count
factors, not measured large database tables.

At query time, the certificate uses only indexed summaries to compute the
minimum telescoping bound over atom orders. It ranks blocks by bound divided
by block size and reads exact count arrays only for selected blocks. The
exact baseline uses the very same predicate-count indexes, multiplying and
summing over every key. For a requested tolerance $\varepsilon$, a positive
interval certifies a prediction $p$ when
$(1-\varepsilon)U\le p\le(1+\varepsilon)L$. A zero interval certifies an empty
result. We test $\varepsilon=0.1$ and $0.5$. Truth is computed separately for
validation and never consulted by the adaptive evaluator. All timing is warm
array access with five repetitions, including bound computation, selection,
and exactification; SQL parsing and offline index construction are excluded.
'''
text+=fig('indexed_scaling','Actual indexed certification time versus exact counting on the same indexes, at 50\% tolerance and 32 classes. A ratio above one favors certification. The right panel reports actual selected key fractions, not a precomputed-truth replay.')
text+=fig('time_to_certificate','Measured time-to-certificate distributions at 131072 keys, 32 classes, and 50\% tolerance. Each family includes 60 query/seed observations. These are warm in-memory component latencies, not end-to-end SQL response times.')
rr=[]
for fam in ['smooth','mixed','heterogeneous','rare_overlap']:
 c=next(c for c in S['indexed'] if c['family']==fam and c['n']==131072 and c['K']==32 and c['epsilon']==.5)
 rr.append([fam.replace('_',' '),f"{c['median_ms']:.3f}",f"{c['exact_ms']:.3f}",f"{c['median_speedup']:.2f}",f"{100*c['mean_work']:.1f}\\%"])
text+=table(['Family','Certified ms','Exact ms','Median ratio','Keys refined'],rr,'Largest indexed pilot, 50\% tolerance and 32 classes. Ratio is the median of paired exact/certified times; it need not equal the ratio of the two marginal medians.','tab:indexed')
text+=r'''Smooth data can certify without accessing per-key arrays, and the relative
advantage grows with domain size. The mixed case demonstrates partial
exactification. Heterogeneous and rare-overlap cases can require essentially
all keys, in which case summary evaluation and block scheduling add overhead
to exact computation. This is a substantive failure regime: a production
system needs a cheap decision to bypass refinement when it is unlikely to
help. No bypass policy has been tuned or credited with hypothetical savings.

Offline cost remains essential. The largest per-key index payload is
12,582,912 bytes (three atoms, eight prefixes, 131072 keys, uint32 counts),
shared by both methods. Our summaries add 18,432 bytes at 32 classes or
73,728 bytes at 128 classes, excluding block-index arrays and object overhead.
The generator/index and summary construction times are recorded separately.
The former includes synthetic data generation, so it is not a database index
build benchmark. No arbitrary-predicate or dynamic-maintenance claim follows.

\subsection{Robustness and failure analysis}
The real-data sweep reports all 146 queries, not only accepted estimates.
The smoothing control reports zeros on nonempty queries explicitly. The
indexed pilot validates every returned interval against independently
computed truth and every returned estimate against its target. Structural
cycle bounds are also checked against exact dense contractions. These checks
are floating-point implementation audits, not machine-verified numerical
certificates. No empirical validation substitutes for the mathematical proof.

The current STATS workload contains no empty results. Synthetic rare-overlap
instances may contain empty results, but they are not a systematic zero-case
test suite. Further experiments must vary overlap independently of result
size and include adversarial zero cases. The most inaccurate real queries,
their predictions under every seed, and the allocation details remain in the
per-query CSV/JSON rather than being removed from the evaluation.

\input{discussion}

\input{multidataset_results}
\input{baseline_results}

\subsection{Planned extensions: what the cloud study must add}
The completed results above populate the central accuracy, smoothing,
structural, and indexed-certification figures. The following studies have no
new numerical results in this preview. They are specified as future work,
not represented by fabricated plots.
\begin{description}
\item[Fresh baseline coverage.] Retrain and validate BayesCard and selected
additional learned and bound-oriented baselines; reproduce reference
configurations before tuning. The STATS FactorJoin experiment reuses one
trained model. Archived predictions are not reintroduced as fresh baselines.
\item[Held-out generalization.] Freeze training/validation/test workloads,
including template-disjoint and predicate-shift tests. Train partition
selection on training data only; report unseen-query performance without
selecting the best configuration using test truths.
\item[Equal-resource frontiers.] Match actual memory or preparation budgets,
report peak RSS, and compare whole inference paths including parsing and
summary lookup. Repeat process-level runs with randomized method order.
\item[Large-scale and higher-arity coverage.] Extend beyond two key domains,
measure cyclic and multi-attribute separators, and implement the relevant
higher-arity certificate before making empirical general-CQ claims.
\item[Optimizer integration.] Compare native estimates, our point estimates,
and a certificate-aware policy in native planning. Include inference,
planning, and execution in the total. Report tail regressions and censored
runs without substituting timeout budgets for execution times. The existing
frozen-estimate pilot does not complete this experiment.
\item[Maintenance and amortization.] Measure initial build cost, repeated
workloads, updates, storage, and break-even query counts against exact indexed
counting. Finite predicate indexes in this preview do not solve arbitrary
predicate maintenance.
\end{description}

\subsection{Reproduction and interpretation}
The artifact contains all new drivers, raw JSON, per-query CSV, nine vector
figures, generated tables, and this LaTeX section. Figure generation reads
measured outputs directly. A standalone wrapper builds this preview with
pdflatex; the section can be adapted into the main paper after replacing
historical pilot material. Source snapshots, dependency environments, input
hashes, and the earlier FactorJoin model are supplied in the reproduction
bundle. Timings are preliminary measurements from a shared environment.

The main evidence is promising point-estimation accuracy on the tested real
workload, a same-sample explanation of some rare-match benefits, recovery of
structure missed by degree partitions, and a demonstrated but conditional
benefit from indexed certification. The failures of certification on rough
factors are equally important. A broader controlled study is required before
claiming practical superiority.
'''
(R/'experiments_preview.tex').write_text(text)
(R/'preview.tex').write_text(r'''\documentclass[11pt,a4paper]{article}
\usepackage[T1]{fontenc}\usepackage{lmodern,microtype,amsmath,amssymb}
\usepackage[margin=25mm]{geometry}\usepackage{graphicx,booktabs,hyperref}
\setlength{\emergencystretch}{3em}
\title{Cardinality Estimation: Experimental Section Preview}
\author{Small-scale measurements and cloud evaluation plan}
\date{16 October 2026}
\begin{document}\maketitle
\input{experiments_preview}
\input{preview_references}
\end{document}
''')
print('section written')
