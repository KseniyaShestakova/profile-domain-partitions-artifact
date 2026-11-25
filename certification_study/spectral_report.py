"""Report the saved spectral audit without rerunning experiments."""
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
from report import table,number,NAMES,METHODS,ROOT

DEST=Path(__file__).parent/'spectral_refinements'


def wins(new,old):return new<old-1e-8*np.maximum(1,old)


def summary(g,scope):
    valid=g.bound_best>1e-8
    ratio=g.loc[valid,'bound_refined']/g.loc[valid,'bound_best']
    win=wins(g.bound_refined,g.bound_best)
    c25=lambda col:int(((g.truth>0)&(g.estimate>0)&(g[col]<=.2*g.estimate)).sum())
    result=dict(scope=scope,n=len(g),positive=int((g.truth>0).sum()),improved=int(win.sum()),
        reduced_10pct=int((ratio<=.9).sum()),halved=int((ratio<=.5).sum()),
        median_new_over_old=float(ratio.median()) if len(ratio) else None,
        min_new_over_old=float(ratio.min()) if len(ratio) else None,
        median_new_over_old_improved=float((g.loc[win,'bound_refined']/g.loc[win,'bound_best']).median()) if win.any() else None,
        certified25_old=c25('bound_best'),certified25_new=c25('bound_refined'))
    if scope=='original':
        result.update(eligible_queries=int((g.eligible_cut_terms>0).sum()),
            boundary_improved=int(wins(g.bound_spectral_boundary,g.bound_boundary).sum()),
            structural_improved=int(wins(g.bound_spectral_structural,g.bound_structural).sum()),
            boundary_beats_best=int(wins(g.bound_spectral_structural,g.bound_best).sum()),
            cross_beats_best=int(wins(g.cross_family_bound,g.bound_best).sum()),
            sample25_old=int(((g.truth>0)&(g.sample_estimate>0)&(g.sample_total_radius<=.2*g.sample_estimate)).sum()),
            sample25_new=int(((g.truth>0)&(g.sample_estimate>0)&(g.refined_sample_radius<=.2*g.sample_estimate)).sum()))
    return result


def main():
    summaries=[];qr=[];pr=[];metadata={};norm_meta=[]
    for name in NAMES:
        q=pd.DataFrame(json.loads((DEST/f'{name}_queries.json').read_text()))
        p=pd.DataFrame(json.loads((DEST/f'{name}_pairs.json').read_text()))
        metadata[name]=json.loads((DEST/f'{name}_meta.json').read_text())
        for df in [q,p]:
            df['refined_integer_lower']=[math.floor(max(0,h-b)) for h,b in zip(df.estimate,df.bound_refined)]
            df['refined_integer_upper']=[math.ceil(h+b) for h,b in zip(df.estimate,df.bound_refined)]
        qr.append(q);pr.append(p)
        for scope,df in [('original',q),('pairs_all',p),('pairs_m2m',p[p.many_to_many])]:
            for (K,method),g in df.groupby(['K','method']):
                summaries.append(dict(dataset=name,K=int(K),method=method,**summary(g,scope)))
        norms=json.loads((DEST/f'{name}_norms.json').read_text())
        counts={mode:sum(r['mode']==mode for r in norms) for mode in ['full_svd','projection_envelope','zero']}
        norm_meta.append(dict(dataset=name,blocks=len(norms),norm_seconds=sum(r.get('seconds',0.) for r in norms),
            **counts,max_categories=max(f['categories'] for f in metadata[name]['families']),
            total_categories=sum(f['categories'] for f in metadata[name]['families']),
            cross_seconds=metadata[name]['cross_seconds'],boundary_seconds=metadata[name]['boundary_seconds'],total_seconds=metadata[name]['total_seconds']))
    pd.concat(qr).to_csv(DEST/'query_certificates.csv',index=False)
    pd.concat(pr).to_csv(DEST/'pair_certificates.csv',index=False)
    pd.DataFrame(summaries).to_csv(DEST/'summary.csv',index=False)
    pd.DataFrame(norm_meta).to_csv(DEST/'costs.csv',index=False)
    (DEST/'summary.json').write_text(json.dumps(dict(rows=summaries,costs=norm_meta),indent=2))
    def get(name,method,scope,K=64):return next(r for r in summaries if (r['dataset'],r['method'],r['scope'],r['K'])==(name,method,scope,K))
    original=[];pairs=[];cost=[]
    for name in NAMES:
        for method,label in METHODS.items():
            r=get(name,method,'original')
            original.append([NAMES[name],label,str(r['n']),str(r['eligible_queries']),str(r['improved']),str(r['halved']),
                             number(r['min_new_over_old']),f"{r['certified25_old']} / {r['certified25_new']}"])
            r=get(name,method,'pairs_m2m')
            pairs.append([NAMES[name],label,str(r['n']),str(r['improved']),str(r['halved']),
                          number(r['min_new_over_old']),f"{r['certified25_old']} / {r['certified25_new']}"])
        r=next(x for x in norm_meta if x['dataset']==name)
        cost.append([NAMES[name],str(r['blocks']),str(r['projection_envelope']),str(r['max_categories']),
                     f"{r['cross_seconds']:.1f}",f"{r['boundary_seconds']:.1f}",f"{r['norm_seconds']:.1f}"])
    pieces=[r'''
\subsection{Empirical Impact of Spectral Refinements}
\label{sec:spectral-experiments}
We now evaluate both refinements from Section~\ref{sec:error-spectral-refinements}
on the same saved frequency (F), spectral (S), and degree-preserving spectral
(D) partitions, at both 32 and 64 blocks. The earlier tables remain the
baseline; the tables below compare each configuration with its own previously
reported best certificate. Source counts are exact, predicates and partitions
are unchanged, and saved-map hashes match the earlier audit.

\paragraph{Boundary refinement: applicability and implementation.}
Theorem~\ref{thm:error-spectral-boundary} is evaluated for every original query.
All atoms in these workloads have at most two join variables. We use the sole
nontrivial cut of a two-variable boundary and retain the earlier bound when
there is no such boundary. IMDb's atoms have only one join variable, so this
refinement cannot apply there. This is a scope limitation, not evidence that
IMDb's residual operator norms are large.

For each eligible binary cell we form its sparse multiplicity matrix and
subtract its mean. Distinct observed row and column keys are retained
individually; all unobserved keys on each side are represented by one
normalized all-ones direction. This orthogonal compression preserves nonzero
singular values and includes the implicit zero tuples. On the compressed
matrix $D$, we compute the full SVD when the smaller dimension is at most 96
and the area is at most 300,000 entries. Otherwise a fixed-seed rank-12
projection with one power step supplies an orthonormal $Q$. We use the
deterministic residual envelope
\begin{equation}
 \|D\|_{\rm op}^{2}\le
 \|Q^\top D\|_{\rm op}^{2}
 +\|D\|_F^{2}-\|Q^\top D\|_F^{2}.
 \label{eq:empirical-norm-envelope}
\end{equation}
Indeed, the squared norm of $Dx$ splits into its orthogonal projected and
residual parts; bound these by their operator and Frobenius norms,
respectively. We also take the smaller of this envelope, the Frobenius bound,
and $\sqrt{\|D\|_1\|D\|_\infty}$. Random probes affect tightness only:
the residual envelope holds for every orthonormal $Q$, so no randomized
confidence claim or unverified leading singular value is used.

For crossing suffix atoms, the slice-rank upper bound is the smaller number
of occupied row or column keys. Products of these bounds are capped by the
ambient matrix dimensions. Admissible cuts use rank one. We use the
relation-local second-moment upper bound on $U_i$; if the suffix contains
only unary atoms, we instead compute its exact squared normalized product
moment by per-key aggregation on each variable and multiply the resulting
independent uniform-domain averages. This does not materialize a multitable
join. The subset dynamic program uses the minimum of the original boundary
term and the spectral term at every transition, and the result is combined
cell by cell with the earlier variance certificate.

\paragraph{Cross-family refinement: a fixed workload representation.}
Theorem~\ref{thm:error-cross-family} is evaluated on all 1,102 diagnostic pairs.
For each table/key-column role, collect every distinct local conjunction in
the original pair workload. A row's derived categorical attribute is its joint
truth signature for these conjunctions, with SQL UNKNOWN treated as false.
The signatures are disjoint categories; every workload predicate is exactly
a Boolean selector of categories. Categories selected by no predicate are
omitted. This is an application of the theorem to a derived attribute, rather
than an assumption that overlapping predicate counts are disjoint.

The resulting sparse key-by-category matrices $A,H$ are fixed for all
partitions. Grouped source scans prepare them, and we compute
$K_\pi=A^\top H-A^\top P_\pi H$ and its full singular value decomposition.
Each query receives $\|K_\pi\|_{\rm op}\|p\|_2\|q\|_2$. All predicates
for a role share the same category space; it is not tailored to an individual
query's observed error. This retrospective workload representation is not a
guarantee for arbitrary unseen predicates. We verify $p^\top K_\pi q$ against
the saved signed error but do not substitute that exact error as the bound.
The cross-family bound is used for an original query only when it has exactly
two atoms; a diagnostic pair bound never replaces a larger query's bound.
Preparing $A^\top H$ performs exact grouped key-count products for the category
families. Its cost can be comparable to evaluating a family of pair queries;
the bound is amortized across predicates and is not available for free from
the deployed point-estimation synopsis.

\paragraph{Tightness and practical significance.}
Let $B_{\rm old}$ be the earlier best bound and $B_{\rm new}$ the minimum
including the applicable new certificates. We call a reduction substantial
when $B_{\rm new}\le B_{\rm old}/2$ on a case with positive old radius.
Improvement counts exclude changes below $10^{-8}$ times the larger of one
and the old radius. Ratios omit old radii at most $10^{-8}$. Thus roundoff
near zero is not reported as a gain. Tables~\ref{tab:spectral-original}
and~\ref{tab:spectral-pairs} report 64 blocks; complete 32- and 64-block
results are exported. In every dataset/method group in these two tables,
the median $B_{\rm new}/B_{\rm old}$ is one: the refinements do not improve
the typical query in these workloads.
''']
    pieces.append(table('Spectral refinements on original queries, $K=64$. Eligible counts queries admitting a nontrivial boundary cut in some atom order. Improved compares against the previous best radius; halved counts at least a factor-two reduction. Min ratio is the smallest positive-baseline $B_{\rm new}/B_{\rm old}$. The last column counts 25\% relative-error certificates before / after, on positive truths.',
        'tab:spectral-original','llrrrrrr',['Dataset','Map','$n$','Eligible','Improved','Halved','Min ratio','$c_{25}$ old / new'],original))
    pieces.append(table('Cross-family spectral refinement on many-to-many diagnostic pairs, $K=64$. These pairs have one shared variable, so the boundary-cut refinement is inapplicable. Columns compare with the earlier best bound, including the predicate-family certificate where available.',
        'tab:spectral-pairs','llrrrrr',['Dataset','Map','$n$','Improved','Halved','Min ratio','$c_{25}$ old / new'],pairs))
    # Data-specific numerical conclusions are generated from the saved records.
    sf=get('stats','frequency','original');ss=get('stats','spectral','original');sd=get('stats','degree_preserved','original')
    fs=get('financial','spectral','original');fd=get('financial','degree_preserved','original')
    im=[get('imdb',m,'pairs_m2m') for m in METHODS]
    pieces.append(
        f"On original STATS queries, F/S/D improve {sf['improved']}/{ss['improved']}/{sd['improved']} of 146 bounds, "
        f"with {sf['halved']}/{ss['halved']}/{sd['halved']} substantial reductions. "
        f"On Financial, the largest S and D reductions are {100*(1-fs['min_new_over_old']):.1f}\\% and {100*(1-fd['min_new_over_old']):.1f}\\%, respectively. "
        "No original IMDb query improves: there is no boundary cut, and the cross-family bound does not beat the existing bounds on its two-atom original queries.\n\n"
        f"The clearest substantial gains occur on IMDb's diagnostic many-to-many pairs. F/S/D improve "
        f"{im[0]['improved']}/{im[1]['improved']}/{im[2]['improved']} of 47 bounds; "
        f"{im[0]['halved']}/{im[1]['halved']}/{im[2]['halved']} are at least halved. "
        f"The strongest reductions are factors of {1/im[0]['min_new_over_old']:.2f}, {1/im[1]['min_new_over_old']:.2f}, and {1/im[2]['min_new_over_old']:.2f}. "
        f"The numbers certified at 25\\% rise from {im[0]['certified25_old']}/{im[1]['certified25_old']}/{im[2]['certified25_old']} "
        f"to {im[0]['certified25_new']}/{im[1]['certified25_new']}/{im[2]['certified25_new']}. "
        "Financial's many-to-many pair bounds do not improve; their existing predicate-family certificates are already competitive.\n")
    stats32=[get('stats',m,'original',32) for m in METHODS]
    imdb32=[get('imdb',m,'pairs_m2m',32) for m in METHODS]
    financial32=[get('financial',m,'original',32) for m in METHODS]
    pieces.append(
        f"At 32 blocks, STATS has {stats32[0]['halved']}/{stats32[1]['halved']}/{stats32[2]['halved']} "
        "original-query radii at least halved under F/S/D. "
        f"Financial has {financial32[0]['halved']}/{financial32[1]['halved']}/{financial32[2]['halved']}, "
        "and IMDb again has none. On IMDb's many-to-many pairs at this budget, the 25\\% counts rise from "
        f"{imdb32[0]['certified25_old']}/{imdb32[1]['certified25_old']}/{imdb32[2]['certified25_old']} to "
        f"{imdb32[0]['certified25_new']}/{imdb32[1]['certified25_new']}/{imdb32[2]['certified25_new']}. "
        "The large STATS reductions jointly use spectral information and exact unary-suffix selectivity; "
        "they should not be attributed to small operator norms alone.\n")
    qfull=pd.concat(qr)
    candidates=qfull[(qfull.dataset=='stats')&(qfull.K==64)&(qfull.method=='frequency')&(qfull.bound_best>1e-8)].copy()
    ex=candidates.iloc[np.argmin((candidates.bound_refined/candidates.bound_best).to_numpy())]
    pieces.append(f"A large reduction need not produce a useful relative certificate. The strongest relative reduction for STATS F at 64 blocks "
                  f"occurs on original query {int(ex['query'])} (zero-based ID): the radius falls from "
                  f"{number(ex.bound_best)} to {number(ex.bound_refined)}, a factor of {ex.bound_best/ex.bound_refined:.1f}. "
                  f"Its estimate is {number(ex.estimate)} and its true count is {number(ex.truth)}; "
                  f"the refined integer interval is still $[0,{int(ex.refined_integer_upper):,}]$.\n")
    orig=[r for r in summaries if r['scope']=='original']
    delta=sum(r['certified25_new']-r['certified25_old'] for r in orig)
    sampledelta=sum(r['sample25_new']-r['sample25_old'] for r in orig)
    pieces.append(f"Across both block budgets and all three partition methods, the original workloads gain {delta} additional 25\\% certificates "
                  f"and the sampled estimates gain {sampledelta}. "
                  "Structural refinements do not remove the conservative sampling envelope. Smaller bounds also do not establish smaller actual error for every query, "
                  "and these results do not change the earlier failure of the tested common-signal dominance condition on many-to-many pairs.\n")
    pieces.append(r'''
\paragraph{Cost, validation, and reproducibility.}
Table~\ref{tab:spectral-cost} reports wall times for one audit run per dataset,
with numerical kernels and DuckDB each restricted to one thread. Cross-family
time includes category scans, sparse cross products, and full SVDs; boundary
time includes exact filtered statistics and the subset dynamic program as
well as norm preparation. Norm-only time is the summed time inside the norm
routine. These are offline audit costs on warm local data, not optimized
synopsis-build or optimizer-latency measurements, and no speedup claim is made.
''')
    pieces.append(table('Offline audit cost across both budgets and all three maps. Cells counts nonempty binary atom cells processed for norms; projected counts those requiring the projection/residual envelope. Max categories is the largest derived attribute domain for a table/key role. Times are seconds.',
        'tab:spectral-cost','lrrrrrr',['Dataset','Cells','Projected','Max categories','Cross','Boundary','Norm only'],cost))
    pieces.append(r'''
All 1,932 original-query and 6,612 pair/configuration records preserve their
earlier estimates and are checked for coverage and monotone bound refinement.
Forty independent small bag-valued queries exercise admissible and crossing
cuts: the sparse compressed dynamic program agrees with dense exhaustive
atom-order enumeration, and the resulting bounds contain the true error.
Forty-five separate matrix tests compare the norm envelopes with full dense
SVD, including ten cases using the projection branch. Full and compressed
matrix sizes, norm modes, and per-cell timings are retained in JSON artifacts.

As in the earlier audit, these are exact-arithmetic theorem evaluations in
binary64, checked with a relative numerical tolerance of $10^{-8}$, not
validated floating-point interval enclosures. Integer count endpoints in the
exports are rounded outward for presentation. The deterministic residual
envelope resolves truncation uncertainty, but does not by itself certify
roundoff in matrix products or singular value calculations.

Run \code{certification\_study/spectral\_refinements.py} with argument
\code{stats}, \code{imdb}, or \code{financial} using the study Python
environment; then run \code{verify\_spectral.py} and
\code{spectral\_report.py} from the same directory. Artifacts are under
\code{certification\_study/spectral\_refinements/}, including per-query and
per-pair certificates, summaries for both budgets, costs, and verification.
''')
    (ROOT/'output/pdf/block_point_spectral_experiments.tex').write_text('\n\n'.join(pieces)+'\n')
    print('Wrote spectral report and exports',len(pd.concat(qr)),len(pd.concat(pr)))


if __name__=='__main__':main()
