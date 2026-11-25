"""Generate audit summaries, per-query certificate CSVs, and manuscript section."""
import ast
import argparse
import csv
import json
import math
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(__file__).resolve().parent
NAMES={'stats':'STATS','imdb':'IMDb (full)','financial':'Financial'}
METHODS={'frequency':'F','spectral':'S','degree_preserved':'D'}


def number(x):
    if x is None:return '--'
    if x==0:return '0'
    if abs(x)>=1e5 or abs(x)<.001:
        mantissa,exponent=f'{x:.2e}'.split('e')
        return '$'+mantissa+r'\!\times\!10^{'+str(int(exponent))+'}$'
    return f'{x:.3g}'


def table(caption,label,columns,header,rows):
    return '\n'.join([r'\begin{table*}[t]',r'\centering\small',
        r'\caption{'+caption+'}'+r'\label{'+label+'}',
        r'\begin{tabular}{'+columns+'}',r'\toprule',
        ' & '.join(header)+r'\\',r'\midrule',
        *[' & '.join(row)+r'\\' for row in rows],r'\bottomrule',r'\end{tabular}',r'\end{table*}'])


def write_csv(path,rows):
    fields=list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',newline='') as out:
        writer=csv.DictWriter(out,fields);writer.writeheader();writer.writerows(rows)


def main():
    global OUT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,default=OUT)
    parser.add_argument('--tex-output',type=Path,default=ROOT/'output/pdf/block_point_error_experiments.tex')
    args=parser.parse_args()
    OUT=args.input.resolve()
    data={};all_queries=[];all_pairs=[];all_summary=[]
    comparisons=[];assumption_summary=[]
    for name in NAMES:
        data[name]={kind:json.loads((OUT/f'{name}_{kind}.json').read_text())
                    for kind in ['queries','pairs','summary','assumptions','rms']}
        ds=data[name]
        for r in ds['queries']:
            rec=dict(r)
            rec['certified_relative_error']=r['bound_best']/(r['estimate']-r['bound_best']) if r['estimate']>r['bound_best'] else None
            rec['integer_lower']=math.floor(r['lower']);rec['integer_upper']=math.ceil(r['upper'])
            rec['sample_integer_lower']=math.floor(r['sample_lower']);rec['sample_integer_upper']=math.ceil(r['sample_upper'])
            all_queries.append(rec)
        for r in ds['pairs']:
            rec={k:v for k,v in r.items() if k not in ['calibration','tables','source_queries']}
            rec['tables']=' | '.join(r['tables']);rec['source_queries']=' '.join(map(str,r['source_queries']))
            rec['calibration_bound']=r['calibration']['bound'] if r['calibration'] else None
            rec['calibration_attribute']=r['calibration']['attribute'] if r['calibration'] else None
            rec['predicate_family']=r['calibration']['kind'] if r['calibration'] else None
            rec['integer_lower']=math.floor(max(0,r['estimate']-r['bound_best']))
            rec['integer_upper']=math.ceil(r['estimate']+r['bound_best'])
            rec['certified_relative_error']=r['bound_best']/(r['estimate']-r['bound_best']) if r['estimate']>r['bound_best'] else None
            all_pairs.append(rec)
        for scope in ['query_summary','pair_summary']:
            all_summary.extend(dict(dataset=name,scope=scope,**s) for s in ds['summary'][scope])
        suff=[x for x in ds['assumptions']['frequency_sufficiency'] if x['variance']>0 and ast.literal_eval(x['atom'])[-1]]
        rr=ds['assumptions']['comparison_rows']
        condition={}
        for K in [32,64]:
            f={r['pair']:r for r in rr if r['K']==K and r['method']=='frequency'}
            for method in ['spectral','degree_preserved']:
                spectral=[r for r in rr if r['K']==K and r['method']==method]
                passes=[]
                for r in spectral:
                    other=f[r['pair']]
                    margin=other['J']-r['J']-other['D']-r['D']
                    tolerance=1e-8*max(1,other['J'],r['J'],other['D'],r['D'])
                    passed=margin>tolerance
                    comparisons.append(dict(dataset=name,pair=r['pair'],K=K,method=method,margin=margin,tolerance=tolerance,
                                            passes=passed,many_to_many=r['many_to_many']))
                    if passed:passes.append(r)
                condition[K,method]=(len(passes),sum(r['many_to_many'] for r in passes),len(spectral))
        assumption_summary.append(dict(dataset=name,filtered_atoms=len(suff),
            median_frequency_R2=float(np.median([r['frequency_R2'] for r in suff])),
            median_profile_R2=float(np.median([r['profile_R2'] for r in suff])),
            spectral_passes=condition[64,'spectral'][0],degree_passes=condition[64,'degree_preserved'][0],
            spectral_m2m_passes=condition[64,'spectral'][1],degree_m2m_passes=condition[64,'degree_preserved'][1],pairs=condition[64,'spectral'][2]))
    write_csv(OUT/'query_certificates.csv',all_queries)
    write_csv(OUT/'pair_certificates.csv',all_pairs)
    write_csv(OUT/'summary.csv',all_summary)
    write_csv(OUT/'comparison_conditions.csv',comparisons)
    write_csv(OUT/'assumption_summary.csv',assumption_summary)
    write_csv(OUT/'rms_certificates.csv',[dict(dataset=name,**r) for name,ds in data.items() for r in ds['rms']['results']])

    original=[];pairs=[];examples=[];sampling=[];rms=[];assumptions=[]
    for name,ds in data.items():
        def summary(scope,K,method,group='all'):
            return next(s for s in ds['summary'][scope] if s['K']==K and s['method']==method and s['group']==group)
        first=min(r['query'] for r in ds['queries'] if r['many_to_many'])
        for method,short in METHODS.items():
            a=summary('query_summary',32,method);b=summary('query_summary',64,method)
            original.append([NAMES[name],short,str(b['positive']),number(a['median_bound_over_estimate']),str(a['certified_25pct']),
                             number(b['median_bound_over_estimate']),str(b['certified_10pct']),str(b['certified_25pct']),number(b['median_bound_over_error'])])
            p=summary('pair_summary',64,method,'many_to_many')
            pairs.append([NAMES[name],short,str(p['count']),number(p['median_variance_over_estimate']),number(p['median_boundary_over_estimate']),
                          number(p['median_bound_over_estimate']),number(p['median_bound_over_error']),str(p['certified_10pct']),str(p['certified_25pct'])])
            r=next(r for r in ds['queries'] if r['K']==64 and r['method']==method and r['query']==first)
            examples.append([NAMES[name]+f' / {first}',short,f"{r['truth']:,}",f"{r['estimate']:,.2f}",f"{r['bound_best']:,.2f}",
                             f"[{math.floor(r['lower']):,}, {math.ceil(r['upper']):,}]"])
            sampling.append([NAMES[name],short,str(b['positive']),number(b['median_sample_radius_over_estimate']),str(b['sample_certified_25pct']),
                             str(b['sample_coverage'])+'/'+str(b['count'])])
            r=next(r for r in ds['rms']['results'] if r['K']==64 and r['method']==method)
            rms.append([NAMES[name],short,number(r['actual_RMSE']),number(r['rms_certificate']),number(r['certificate_over_actual']),
                        number(r['balanced_over_frequency_certificate'])])
        a=next(x for x in assumption_summary if x['dataset']==name)
        assumptions.append([NAMES[name],str(a['filtered_atoms']),number(a['median_frequency_R2']),number(a['median_profile_R2']),
                            str(a['spectral_passes'])+'/'+str(a['pairs']),str(a['degree_passes'])+'/'+str(a['pairs'])])

    pieces=[r'''
\section{Empirical Audit of Error Certificates}
\label{sec:certificate-experiments}
We evaluate Section~\ref{sec:error-bounds} on STATS, full-row IMDb/JOB-light,
and Financial/Berka. The purpose is to measure which bounds are informative
and whether the sufficient comparison assumptions hold, not to select new
partitions using the answers. The results support an advantage for spectral
partitions on some workloads, but do not establish a general dominance theorem.

\subsection{Data, Partitions, and Evaluation Populations}
STATS contains 1,029,842 rows and 146 queries, all with positive counts.
Full IMDb contains 62,121,470 rows in the six projected JOB-light tables,
2,528,312 movie keys, and the existing 70 positive-answer queries; no 1\%
subdatabase is used here. Financial contains 1,079,680 rows and the existing
106 custom queries, including five zero answers. These are the same source
snapshots and projections as the preceding experiments.

We use the saved frequency (F), original 16-component spectral (S), and
degree-preserved spectral (D) maps at $K=32,64$, with the domain-size caps
and singleton rules of their original runs. No maps are refitted. In particular,
F retains its heavy-key singleton reservation; S and D are the original
unprotected variants. The comparison evaluates the complete saved methods,
not an ablation that holds singleton placement fixed.

The original queries have at most two equality-variable groups and between two
and seven atoms. We separately form two-atom diagnostic joins from every pair
of co-occurring atoms sharing a variable, retain their local predicates, and
remove the other atoms. We deduplicate exact factor signatures and orient each
pair lexicographically, without consulting its error. All such pairs share
exactly one variable in these workloads. Other columns become private and are
summed out. This yields 822 STATS, 174 IMDb, and 106 Financial pairs. They are
diagnostic subjoins, not additional independent benchmark observations.

An edge is classified as observed many-to-many when at least one common key has
unfiltered multiplicity greater than one on both sides. This is checked from
the data, rather than inferred from table names. We additionally record the
same test after filtering. There are 389, 47, and 12 unfiltered many-to-many
pairs, respectively; original queries containing such an edge number 141, 67,
and 12. The Financial many-to-many cases are transaction/order joins. Thus the
original full workloads and the many-to-many pair subsets are different
evaluation populations and must not be pooled.

\subsection{Certificates, Assumptions, and Verification}
For every original query we compute the variance and boundary certificates from
exact filtered atom counts. Missing Cartesian key tuples contribute zeros.
The variance certificate takes the better of input and reverse atom orders
within each complete block cell. The boundary certificate minimizes over all
atom orders within each cell by a subset dynamic program.

For clarity, fix one cell and an atom subset $S$. Let
$J_i(S)=V_i\cap\bigcup_{j\in S\setminus\{i\}}V_j$, and let $d_i(J_i(S))$
be its boundary discrepancy. Set $H(\varnothing)=0$. Then
\begin{align}
 H(S)=\min_{i\in S}\Biggl\{&\mu_i H(S\setminus\{i\})\nonumber\\
 &+d_i(J_i(S))\Biggl[
 \prod_{j\in S\setminus\{i\}}M_j
 -\prod_{j\in S\setminus\{i\}}\ell_j\Biggr]\Biggr\}.
 \label{eq:certificate-dp}
\end{align}
For a fixed first atom, its discrepancy term has the displayed suffix range;
every remaining term is multiplied by its nonnegative mean $\mu_i$.
Induction over subset size therefore proves that this recurrence computes the
minimum ordered boundary certificate. Empty boundaries have discrepancy zero.

For a two-atom query we also evaluate Theorem~\ref{thm:error-calibration} when
the second canonical atom has a local predicate. We vary its first declared
predicate over all category equalities or all thresholds of the same direction,
holding the other predicates on both atoms fixed. This rule is fixed before
evaluating errors. The actual predicate is a member of the family. The statistic
$G_\pi$ is prepared from exact key counts and a grouped scan of the second table;
no many-to-many result is materialized. The family certificate is available for
663/822 STATS, 143/174 IMDb, and 93/106 Financial pairs; within the many-to-many
subsets the counts are 300/389, 31/47, and 12/12. Pairs without such a predicate
retain their structural certificate. A pair certificate is never substituted
for a larger query's certificate.

Let $B$ denote the minimum applicable structural/family radius and let
$H=C_\pi$. We report $\rho=B/H$ for positive estimates, and slack
$B/|C-H|$ on nonzero-error cases. These are different notions of tightness:
a better point estimate can reduce $\rho$ while increasing slack.
At tolerance $\varepsilon$, acceptance uses
$B\le\varepsilon H/(1+\varepsilon)$, without q-error flooring.
Positive-answer queries form the relative-certification denominators; zero
answers are reported separately. For slack only, errors below
$10^{-8}\max_{z\in\{1,C\}}z$ are treated as numerical zero and excluded.

All 322 original truths were recomputed from grouped bag counts and matched the
saved answers. All 1,932 census and all 1,932 seed-17 sampled estimates reproduced
their saved results within numerical tolerance. There are 6,612 pair/configuration
records. Sixty independent random small multitable instances also verify the
subset dynamic program against exhaustive atom-order enumeration.

The reported certificates are evaluations of exact-arithmetic theorems in
binary64, not an implementation of validated interval arithmetic. All bound
inequalities pass a relative numerical tolerance of $10^{-8}$ against the
larger count/radius scale. The largest raw floating discrepancy was less than
$5\times10^{-6}$ rows, on a sharp pair bound. Displayed interval endpoints are
rounded outward to integer counts; this presentation rounding does not replace
a formal rounding-error enclosure for production certification.

\subsection{Original-Workload Certificates}
Table~\ref{tab:cert-original} reports the complete original workloads. At 64
blocks, spectral partitions reduce the median normalized radius on IMDb and
Financial. For example, IMDb's median $\rho$ drops from 18.70 with F to 7.02
with S and 4.77 with D. These radii remain too large for most relative claims:
only 1, 1, and 2 of 70 queries, respectively, obtain a 25\% certificate.
Financial improves from 29/101 certified positive queries with F to 39/101
with S and 49/101 with D.

STATS does not show uniform spectral improvement. At 64 blocks, S has a larger
median radius than F and certifies fewer queries at 25\%; D has a smaller
median radius but still certifies only 3/146. At 32 blocks all three methods
certify at most three STATS queries. Small median point error or small feature
loss is therefore insufficient to make the universal multitable certificate
informative. At $K=64$, none of the 67 IMDb original queries containing a
many-to-many edge obtains a 25\% certificate. All 12 Financial many-to-many
queries do so under every method. For Financial's five zero answers, S and D
give an integer upper bound below one on four cases, while F does so on none.
''']
    pieces.append(table('Original-workload census certificates. F: frequency; S: spectral; D: spectral with raw degrees. $n_+$ is the number of positive answers. $c_{25}$ and $c_{10}$ count certified 25\% and 10\% relative errors; all radii are evaluated without answer flooring. Slack uses nonzero-error cases.',
        'tab:cert-original','llrrrrrrr',
        ['Dataset','Map','$n_+$',r'$\rho_{32}$ med.','$c_{25,32}$',r'$\rho_{64}$ med.','$c_{10,64}$','$c_{25,64}$','Slack$_{64}$ med.'],original))
    pieces.append(r'''
\subsection{Many-to-Many Pair Tightness}
Table~\ref{tab:cert-pairs} isolates the observed many-to-many pairs at 64 blocks.
The family-aware bound is often much tighter than the generic variance and
boundary bounds. On Financial, S's median variance radius relative to the
estimate is 0.289, whereas its best radius is 0.00546. For IMDb, the best
median radius improves from 0.977 with F to 0.340 with S and 0.259 with D;
25\% coverage rises from 7/47 to 18/47 and 21/47.

STATS has a mixed distribution: S certifies more many-to-many pairs at 10\%
than F (124 versus 42), but fewer at 25\% (157 versus 184), and its median
normalized radius is larger. Neither summary implies stochastic dominance.
Directly comparing absolute radii, S is smaller than F on 212/389 STATS,
43/47 IMDb, and 12/12 Financial many-to-many pairs; D is smaller on 217/389,
46/47, and 12/12. Thus the comparison changes with the workload and the accuracy
criterion. On IMDb, S and D also have larger median slack than F: their actual
errors shrink faster than their certified radii.

Table~\ref{tab:cert-intervals} gives concrete census intervals for the
lowest-index original query with an observed many-to-many edge in each dataset.
This deterministic selection rule includes an uninformative IMDb example rather
than selecting only successful certificates. Complete intervals for both budgets
and every query are provided in the CSV artifacts.
''')
    pieces.append(table('Observed many-to-many diagnostic pairs, $K=64$. All $n$ answers in these subsets are positive. Variance, boundary, and best columns are medians of their respective radius divided by the estimate. Best combines available certificates, including predicate-family maxima where applicable. Slack is best radius divided by actual absolute error.',
        'tab:cert-pairs','llrrrrrrr',
        ['Dataset','Map','$n$','Variance','Boundary','Best','Slack','$c_{10}$','$c_{25}$'],pairs))
    pieces.append(table('Concrete census certificates at $K=64$ for the first original many-to-many query in each dataset (zero-based query IDs). Decimal estimates/radii are rounded for display; interval endpoints are rounded outward from the unrounded computed values. These are structural intervals, not sampled-estimator intervals.',
        'tab:cert-intervals','llrrrr',
        ['Dataset / ID','Map','True count','$C_\pi$','Radius $B$','Count interval'],examples))
    pieces.append(r'''
\subsection{Do the Sufficient Assumptions Hold?}
We rebuild a full, untruncated diagnostic feature matrix
$X=[H\ L\ A]$, using the marginal context histograms, scaled log degrees,
and scaled raw degrees defined in Section~\ref{sec:partitions}. These float64
diagnostic features are shared by all partitions and do not refit the maps.
They are not claimed to reproduce the stored historical randomized embeddings.

For each distinct nonconstant filtered atom on a projected join key, we fit
an affine regression on combined frequency $g$, and an affine regression on
$X$, as defined in Section~\ref{sec:error-affine-profiles}.
Table~\ref{tab:cert-assumptions} reports in-sample $R^2$ using
Equation~\eqref{eq:profile-r2-definition}. The much higher
profile scores support feature sufficiency relative to a single combined-degree
coordinate, but are not held-out predictive guarantees. This tests a global
affine instantiation of the frequency assumption, not every possible nonlinear
Lipschitz representation in Section~\ref{sec:error-frequency}.

To test Theorem~\ref{thm:error-profile-comparison}, fit the first canonical
atom's signal $Xa_q$ by centered least squares (pseudoinverse cutoff $10^{-10}$).
Project the second atom onto that fitted signal to choose $\lambda_q$, and
compute the exact residual energies needed for $D(\pi)$ from the full data.
The intercepts are separated. No true join count is used in these fits.
The fitted representation is fixed across all candidate partitions.
We test the strict comparison with a numerical margin tolerance of $10^{-8}$
times the larger of one and the four participating $J,D$ values.

The sufficient inequality fails on every STATS and Financial pair for both
spectral variants. On IMDb it passes for 2/174 pairs with S and 3/174 with D;
all passing cases involve the unique-key title table. It passes on \emph{no}
observed many-to-many pair in any dataset, at either block budget. The summed
workload comparison also fails in each dataset. Thus this tested common-signal
model does not prove the observed many-to-many spectral advantage. This is
failure of a sufficient condition under the specified fit, not proof that no
other representation could certify it.

The strong small-variation regime of Equation~\eqref{eq:error-general-normalized}
is also uncommon. At $K=64$, the median fraction of model contribution coming
from cells in which \emph{every} atom has coefficient of variation at most 0.1
is zero for S and D on all three datasets. For F it is zero on STATS, 0.00253
on IMDb, and 0.00334 on Financial. Large variation remains even when the
predicate-family discrepancy is small, explaining why generic variance bounds
can discard useful cancellation.
''')
    pieces.append(table('Assumption audit. The $R^2$ medians use only distinct nonconstant filtered atom vectors; unfiltered and constant factors are excluded. Pass counts test the actual-error sufficient inequality at $K=64$ over all diagnostic pairs. No passing pair is observed many-to-many.',
        'tab:cert-assumptions','lrrrrr',
        ['Dataset','Filtered atoms','$R^2(g)$ med.','$R^2(X)$ med.','S passes','D passes'],assumptions))
    pieces.append(r'''
\subsection{An Independent-Choice RMS Test}
Theorem~\ref{thm:error-rms} assumes independent choices of the two predicates,
which the co-occurring pair workload need not satisfy. We therefore construct
an additional complete cross-product workload for one many-to-many role pair
per dataset. Select the role pair with the most distinct co-occurring predicate
pairs, breaking ties lexicographically, without consulting errors. Cross all
distinct predicates observed on its two sides and weight the choices uniformly
and independently. The selections are badges.UserId/posts.OwnerUserId on STATS
($19\times41=779$ queries), movie\_companies.movie\_id/movie\_info.movie\_id on
IMDb ($3\times5=15$), and orders.account\_id/trans.account\_id on Financial
($12\times2=24$). These diagnostic workloads are additional to the original
queries and the deduplicated co-occurring pairs.

Table~\ref{tab:cert-rms} reports actual RMSE, the product-of-residual-norms
certificate, and the balanced certificate using $t$ selected from F as in
Section~\ref{sec:error-rms}. Only on IMDb do the spectral balanced certificates
improve on F, by factors 0.481 and 0.311 at 64 blocks. On STATS both the actual
RMSE and the certificate worsen. On Financial, actual spectral RMSE falls by
about 91\%, yet the balanced certificate worsens. This is an empirical example
of the distinction between improving an upper bound and improving the error.
''')
    pieces.append(table('Independent-choice many-to-many RMS diagnostics, $K=64$. $U$ is the product-of-residual-norms RMS certificate. The final column divides the balanced certificate by the frequency certificate; values below one establish certificate improvement, not a universal per-query error ordering.',
        'tab:cert-rms','llrrrr',
        ['Dataset','Map','Actual RMSE','$U$','$U$/RMSE','Balanced/F'],rms))
    pieces.append(r'''
\subsection{Sampled Estimates and Certified Intervals}
We reproduce the existing uniform samples with seed 17 and at most 8,192 rows
per table. Theorem~\ref{thm:error-sampling} is evaluated with $\delta=0.05$
\emph{per dataset}, simultaneously over all original queries and all six
partition configurations. The union counts every factor cell, including
observed zeros: $L$ is 1,041,120 for STATS, 73,152 for IMDb, and 893,952 for
Financial. No independence between queries or partition configurations is
assumed. The three dataset-level guarantees are not asserted to be a single
joint 95\% guarantee.

For each query we export the asymmetric interval from
Equation~\eqref{eq:error-final-interval}, as well as the symmetric radius $B+S$
around the sampled estimate. Table~\ref{tab:cert-sampling} shows that this
distribution-free additive sampling bound is very conservative. No original
STATS or IMDb query obtains a 25\% relative certificate at either budget.
Financial has 4, 22, and 22 certified queries at $K=64$, but all of them use
only tables retained in full. No query with a genuinely sampled table is
certified at 25\% in these runs. Every computed interval contains its saved
true count in this seed; one realization is not an empirical validation of
the nominal confidence level. Large upper radii for F partly reflect its
small singleton cells under a cellwise additive envelope, not correspondingly
large observed errors.

\paragraph{Scope and reproducibility.}
The audit uses exact filtered count vectors, conditional extension statistics,
and extra predicate-family scans. It does not show that the deployed synopsis
can compute these certificates at its existing memory budget or optimizer
latency. The workloads are retrospective, with correlated predicates and
templates; no significance or held-out-generalization claim is made. Saved map
hashes identify the compared partitions. Results support tighter certificates
for spectral methods on some datasets, while exposing substantial failures of
the general sufficient assumptions and of the additive sampling certificate.

Run \code{multidataset_study/bc-env/bin/python certification_study/run.py}
with \code{stats}, \code{imdb}, or \code{financial}; then run
\code{certification_study/verify.py} and \code{certification_study/report.py}
with the same Python environment. The directory contains per-dataset JSON,
\code{query_certificates.csv}, \code{pair_certificates.csv},
\code{comparison_conditions.csv}, and \code{rms_certificates.csv}.
Query CSVs include every absolute radius, census interval, and sampled interval
at both block budgets; they retain zero-answer cases and identify many-to-many
subsets. All source databases, queries, and fitted maps remain unchanged.
''')
    pieces.append(table('Sampled-estimator certificates, $K=64$, seed 17. Median $(B+S)/\widehat C_\pi$ excludes zero estimates and uses positive truths. Coverage is the observed number of containing intervals, not an estimated confidence level. Every accepted Financial case uses census tables only.',
        'tab:cert-sampling','llrrrr',
        ['Dataset','Map','$n_+$','Median radius/estimate','$c_{25}$','Observed coverage'],sampling))
    # Flush experiment tables before returning to implementation sections.
    pieces.append(r'\clearpage')
    pieces.append(r'\input{block_point_spectral_experiments.tex}')
    pieces.append(r'\clearpage')
    args.tex_output.write_text('\n\n'.join(pieces)+'\n')
    metadata=dict(original_records=len(all_queries),pair_records=len(all_pairs),
                  datasets=list(NAMES),assumption_summary=assumption_summary,
                  arithmetic='float64 theorem evaluations; no validated directed rounding; CSV integer endpoints rounded outward',
                  confidence='95% simultaneous within each dataset over original queries and six configs, one fixed seed; not jointly 95% across all datasets')
    (OUT/'report_summary.json').write_text(json.dumps(metadata,indent=2))
    print('Wrote CSVs and manuscript section:',metadata['original_records'],metadata['pair_records'])


if __name__=='__main__':main()
