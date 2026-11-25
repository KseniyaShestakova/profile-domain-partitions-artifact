from pathlib import Path
import json
R=Path(__file__).resolve().parent;S=json.loads((R/'baseline_results/summary.json').read_text())
names={'imdb_1pct':r'IMDb 1\%','tpch_0.01':'TPC-H 0.01','tpch_0.1':'TPC-H 0.1'}
text=r'''\subsection{Fresh FactorJoin and BayesCard comparisons}
We freshly trained FactorJoin and BayesCard on the same reduced IMDb and
TPC-H-derived inputs. All 176 encoded SQL queries were checked against the
original exact counts. IMDb uses all 70 JOB-light queries on the 1\%
movie-key subdatabase; each TPC-H scale uses the 53 custom join-count queries,
not the official 22-query benchmark. All final adapted runs returned estimates
for all queries. These are one-configuration pilots, with no workload tuning
or matched training/storage budget.

FactorJoin uses greedy 200-bin partitioning and two-dimensional join-key
factors. BayesCard uses a freshly trained pairwise outer-join ensemble,
Chow--Liu networks, 30 MCVs/60 bins, a 200,000-row structure-learning cap,
and exact-JIT inference. Its greedy ensemble selection does not use RDC.
Both implementations use Python 3.9; our block measurements use Python 3.12.
TPC-H schemas and numeric encodings are adapters, not published tuned
baseline configurations. Training uses full projected tables; the sampled
block variant retains at most 8192 rows per table.

\paragraph{Implementation checks.}
We report repaired baselines to avoid advantages from known implementation
defects. FactorJoin needed a small-domain return-type repair and preservation
of valid bin zero, which its BN inference otherwise treats as NULL. The latter
caused ten false zeros on nonempty SF~0.1 queries. BayesCard needed metadata
enum alignment, consistent type detection and discretization thresholds,
and the identity $P(\mathrm{TRUE})=1$ for empty evidence in its JIT routine.
Out-of-support numerator predicates use its existing estimate floor of one.
All changes are in wrappers; the pinned upstream source is unchanged.
Original and intermediate outputs are retained. These adapted results should
be independently checked against baseline-author expectations before making
a final superiority claim.

\begin{table}[htbp]\centering\footnotesize
\setlength{\tabcolsep}{4pt}
\begin{tabular}{@{}llrrr@{}}\toprule
Dataset & Method & Median q & p95 q & Within 50\% \\\midrule
'''
for name in names:
 for method,label in [('factorjoin_repaired','FactorJoin (repaired)'),('bayescard','BayesCard (adapted)'),('block_stratified','Sampled block')]:
  rr=[r for r in S if r['dataset']==name and r['method']==method]
  def fmt(k,d=3):
   v=[r[k] for r in rr];a=min(v);b=max(v);return f'{a:.{d}f}' if a==b else f'{a:.{d}f}--{b:.{d}f}'
  text+=f"{names[name]} & {label} & {fmt('q50')} & {fmt('q95')} & {fmt('within50',0)}/{rr[0]['positive']} "+r'\\'+'\n'
text+=r'''\bottomrule\end{tabular}
\caption{Fresh baseline comparison on nonempty answers: 62 for IMDb and 51
for each TPC-H scale. Q-error floors predictions at one. Block rows show
three-seed ranges for $K=256$, stratified sampling, cap 8192. Within 50\%
means observed relative error, not a certificate. Empty answers and failures
are accounted for separately.}\label{tab:freshbaselines}\end{table}

\paragraph{What the results mean.}
The sampled block estimator has lower median and p95 errors than these
FactorJoin configurations on all three datasets. On reduced IMDb, it also
has lower median and p95 errors than this BayesCard ensemble. However,
BayesCard is very accurate on the TPC-H templates and is competitive with or
more accurate than our sampled estimator. Hence these experiments do not
support a blanket accuracy advantage over existing learned estimators.
The contrast motivates studying when higher-order dependencies, sparse
matching, and block homogeneity explain the relative performance, rather
than attributing differences solely to the presence of certificates.

BayesCard estimates all eight empty IMDb answers and both empty TPC-H
answers as at least one because of its floor. FactorJoin produces positive
estimates for five of the eight empty IMDb answers and both TPC-H empty
answers. Neither repaired baseline returns a false zero on a nonempty
answer. Empty-result handling must remain a separate evaluation dimension.

\paragraph{Costs and limitations.}
'''
for name in names:
 bc=next(r for r in S if r['dataset']==name and r['method']=='bayescard');fj=next(r for r in S if r['dataset']==name and r['method']=='factorjoin');fr=next(r for r in S if r['dataset']==name and r['method']=='factorjoin_repaired')
 text+=f"For {names[name]}, FactorJoin preparation/training took {fj['training_seconds']:.2f} s and its serialized model occupied {fj['model_bytes']/2**20:.2f} MiB; BayesCard preparation plus training took {bc['preprocessing_seconds']+bc['training_seconds']:.2f} s with {bc['model_bytes']/2**20:.2f} MiB of BN models. Median online times were {fr['median_ms']:.2f} ms and {bc['median_ms']:.2f} ms, respectively.\n"
text+=r'''
BayesCard model sizes exclude its additional planner metadata and preparation
HDF files, whose sizes are recorded in the artifact. Timings are shared-host
diagnostics, with three repetitions per SQL query, including parsing and
factor construction. Repaired FactorJoin inference reuses its freshly trained
model. Original training jobs had some overlap during setup; preparation
costs therefore are not controlled throughput comparisons. Online reruns were
serial after setup. Different interfaces, model budgets, and languages prevent
interpreting these numbers as an end-to-end optimizer speedup. Larger scales,
several training seeds, tuning on separate workloads, and optimizer-level
plan-quality evaluation remain necessary.
'''
(R/'baseline_results/section.tex').write_text(text);(R.parent/'small_scale_study/baseline_results.tex').write_text(text)
p=R.parent/'small_scale_study/write_section.py';s=p.read_text();needle=r'\input{multidataset_results}';
if r'\input{baseline_results}' not in s:s=s.replace(needle,needle+'\n'+r'\input{baseline_results}')
p.write_text(s)
