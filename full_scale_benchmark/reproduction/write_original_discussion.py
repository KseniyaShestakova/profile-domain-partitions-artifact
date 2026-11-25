"""Write discussion and a readable audit report from selected measured evidence."""
import json
from pathlib import Path
import sys

from repro_paths import ROOT, location, configure
configure()
sys.path.insert(0, str(ROOT / 'full_scale_benchmark'))
from write_paper_results import DATASETS, NAMES

def number(value):
    return '--' if value is None else f'{value:,.3f}'

def main():
    selected = json.loads(location('selected_sources').read_text())
    base = location('results') / 'original_matrix_20261112'
    audit = json.loads((base / 'comparison.json').read_text())
    lines = ['# Original-pipeline comparison, November 12', '',
        'All main E2E rows use the shared join-order optimizer and DuckDB. '
        'New transfers keep upstream algorithms, with supplied schemas and documented transport. '
        'Original partial-coverage rows are not filled with adapted predictions. '
        'Historical results are retained when an original replacement fails entirely. '
        'Timing ratios between measurement cohorts are descriptive.', '',
        'CE and E2E are milliseconds; preprocessing is seconds; state is serialized MiB. '
        'Accuracy is median/P95 q-error on supported CE queries; differing coverage prevents a direct aggregate accuracy ranking. E2E means use method-specific coverage; speed-ups use paired queries. '
        'PRICE timeouts are capped at 300 seconds and make its ratios lower bounds. '
        'Existing validated C++ measurements are reused; the redundant timing refresh was stopped and is not selected.', '']
    labels = dict(NAMES, block='Ours: Block', workload_block='Ours: WA', conditional='Ours: CC', deepdb='DeepDB (RDC)', deepdb_interpreted='DeepDB (RDC, Python)')
    fallbacks = []
    for ds, title, total in DATASETS:
        entry = selected[ds]
        lines += [f'## {title} ({total} queries)', '',
            '| Method | CE ms | Prep s | MiB | q50 | q95 | Mean E2E ms | CE/E2E coverage | Evidence |',
            '|---|---:|---:|---:|---:|---:|---:|---:|---|']
        for method, m in entry['metrics'].items():
            track = entry['sources'][method].get('track', 'validated_cpp' if method in ('block','workload_block','conditional') else 'unknown')
            if track == 'older_adapted_fallback':
                fallbacks.append((ds, method))
            vals = [number(m.get(k)) for k in ('ce_ms','preprocessing_seconds','state_mib','q50','q95','e2e_ms')]
            if m.get('state_mib') is not None and m['state_mib'] > entry['budget_bytes']/2**20:
                vals[2] += ' +'
            lines.append('| ' + ' | '.join([labels[method], *vals,
                '/'.join('--' if m.get(k) is None else str(m[k]) for k in ('ce_coverage','e2e_coverage')), track]) + ' |')
        lines += ['', '`+` means over the Block synopsis cap. Unknown values are not zero.', '',
            '| Comparator / Ours: CC E2E | Matched queries | Geometric mean | Median | P95 |',
            '|---|---:|---:|---:|---:|']
        for method, targets in entry['speedups'].items():
            s = targets.get('conditional')
            if s:
                lines.append('| ' + ' | '.join([labels[method], str(s['matched']),
                    *[number(s[k]) for k in ('geometric_mean','median','p95')]]) + ' |')
        lines.append('')
    lines += ['## Fidelity and unresolved cases', '',
        '- Both DeepDB construction strategies are now selected on every dataset. Missing RDC runs use the original database-count branch; existing runs are reused. TPC-H uses separate unchanged pipelines for disconnected components. The normalization mismatch and pandas-only compatibility changes remain disclosed.',
        '- BayesCard retains the explicit fresh `table_set` constructor argument. Supplied-schema runs transfer its advanced STATS notebook configuration, not a published dataset-specific benchmark.',
        '- Both TPC-H BayesCard rows now pass explicit attribute dictionaries through the public API: order dates are continuous, and other entries retain upstream defaults. All upstream Python files are byte-identical to the pinned commit. Training succeeds at both scales; queries 48 and 52 still fail upstream, leaving CE/E2E coverage 51/53. This replaces the adapted SF 0.01 row and the automatically typed SF 0.1 row.',
        '- LpBound transfers retain upstream statistics and inference in a pinned worker; timed IPC connects it to the common executor.',
        '- XDB retains the previously disclosed NULL-key correctness patch. SumRDF retains relational-to-RDF transport. Neither is a byte-identical, adaptation-free reproduction.',
        '- FLAT has no available original multi-table artifact. PRICE TPC-DS now uses supplied schema metadata, as documented for new databases by its original statistics README; original generators, features, padding and checkpoint remain unchanged. All 120 queries complete CE and shared-DuckDB E2E.',
        '- Existing original STATS/full-IMDb FactorJoin, BayesCard, PRICE and LpBound evidence, plus DuckDB and XDB evidence, is retained rather than described as a fresh rerun.', '',
        'Remaining historical adapted cells: ' + ', '.join(f'{d}/{m}' for d,m in fallbacks) + '.', '',
        '### New attempt ledger', '',
        '| Dataset | Method | Configuration folder | Status | CE coverage | Selected | Failure |',
        '|---|---|---|---|---:|---|---|']
    for a in audit['attempts']:
        error = (a.get('error') or a.get('note') or '').strip().splitlines()
        failure = error[-1].replace('|','/') if error else ''
        if not failure and a.get('query_failures'):
            failure='; '.join(sorted({r['error'].replace('|','/') for r in a['query_failures']}))
        lines.append(f"| {a['dataset']} | {a['method']} | {Path(a['source']).parts[-4]} | {a['status']} | {a.get('ce_coverage','--')} | {a['selected']} | {failure} |")
    (base/'REPORT.md').write_text('\n'.join(lines)+'\n')
    previous = json.loads((location('results')/'pipeline_fidelity_audit_20261112.json').read_text())
    old = {(r['dataset'],r['method']):r for r in previous['rows']}
    fidelity = []
    for ds, entry in selected.items():
        for method, meta in entry['sources'].items():
            track = meta.get('track')
            classification = old.get((ds,method),{}).get('classification',track)
            if track == 'original_schema_transfer':
                classification = 'original_core_supplied_schema_with_constructor_workaround' if method=='bayescard' else 'original_core_supplied_schema'
            elif track == 'original_rdc_transfer':
                classification = 'original_rdc_supplied_schema_count_backend' if entry['metrics'][method].get('ce_coverage') else 'original_rdc_resource_limited_construction'
            elif track == 'original_relationship_transfer':
                classification = 'original_relationship_strategy_supplied_schema'
            fidelity.append(dict(dataset=ds,method=method,classification=classification,
                source=meta,metrics=entry['metrics'][method]))
    (base/'selected_fidelity.json').write_text(json.dumps(dict(rows=fidelity,
        scope='Selected evidence after original-source transfer attempts; historical measurements remain explicitly attributed.',
        shared_e2e=previous['shared_e2e']),indent=2)+'\n')

    imdb = selected['imdb_full']['metrics']
    block, wa, cc = [imdb[m] for m in ('block','workload_block','conditional')]
    discussion = r'''\section{Discussion of Experimental Results}
\label{sec:results-discussion}
\subsection{Conditional Counts and Sampling}
On full IMDb, Block, WA and CC have median/P95 q-errors
''' + ', '.join(f"{m['q50']:.3f}/{m['q95']:.3f}" for m in (block,wa,cc)) + r''', respectively.
Their median CE latencies are ''' + ', '.join(f"{m['ce_ms']:.3f}" for m in (block,wa,cc)) + r''' ms.
These results expose the rare-filter failure of block-only sampling in this
configuration. CC changes local filtered-count construction; it does not
remove the final estimator's within-block uniformity approximation.
Benefits differ by dataset and by summary coverage. Sample fallback remains
part of CC, so complete query coverage does not mean every local factor is
served by exact counts. Increasing summary memory is not guaranteed to reduce
join q-error: exact local counts can remove accidental cancellation between
sampling error and block approximation error.

\subsection{What the Original-Pipeline Audit Changes}
The updated tables distinguish algorithm-preserving source transfers from
historical adaptations. Replacing a custom training pipeline can improve or
worsen accuracy, coverage, state size and build cost. We select configurations
by implementation fidelity rather than choosing the best measured error.
An upstream failure is not repaired merely to preserve coverage, and an
original result is not blended with older adapted predictions. Consequently,
some original rows cover fewer queries than the earlier integrations.

DeepDB's new relationship ensembles use the public one-million-row
construction and original inference. The earlier custom pairwise models
used smaller samples and altered inference handling; those results cannot
be called the same pipeline. The original database-backed RDC experiment
also exposed an inner/full-outer population mismatch. Its database-free
branch failed on an undefined logging variable, so we did not claim that
branch was a working fix. The relationship alternative is independently
checked for correct stored populations and explicitly identified as a
different upstream strategy. Both constructions are now reported separately
on every dataset, reusing completed measurements and adding the missing RDC
runs. TPC-DS RDC exhausts the local memory budget during original join-sample
construction (81.8 GB observed footprint on a 24 GB machine); its failed
construction is shown explicitly, without inference metrics. The database-backed RDC calling sequence is retained without correcting
its normalization. Disconnected TPC-H components receive separate unchanged
RDC pipelines and query dispatch; the whole-schema sampler cannot terminate
on that projection. Consequently, configuration coverage is no longer selected
by which alternative happened to finish first. These supplied-schema transfers
do not constitute reproductions of published results on new datasets.

BayesCard's fresh-set constructor argument, XDB's NULL-key correctness patch,
schema transports and shared-optimizer wrappers remain disclosed. These are
not evidence of byte-identical execution of every published artifact.
For the two TPC-H BayesCard runs, a complete type dictionary is passed through
the original training API, declaring numerical order dates continuous and
retaining default detection for other columns. The original detector and
discretizer otherwise disagree at SF 0.01 because they use different
distinct-count thresholds. This configuration avoids that assertion without
changing any upstream Python file. Both runs cover 51 of 53 queries; two
original inference failures remain. The earlier adapted SF 0.01 row is no
longer selected. This is an explicit configuration transfer, not a claim
that the paper used these TPC-H settings. New and retained timing cohorts
were measured separately.

The two failed TPC-H queries (zero-based indices 48 and 52) have zero true
cardinality at both scales. Their predicates require supplier account balances
above 10,000 and 11,000, respectively, outside the observed domain.
BayesCard's original \texttt{parse\_query\_all()} represents the resulting
empty support as \texttt{None}. The ensemble forwards this value to
\texttt{bn.query()}, which evaluates \texttt{len(query)} before its
\texttt{None} check and raises a \texttt{TypeError}.
We preserve the original decode-then-infer calling sequence and report
51/53 CE and E2E coverage at each scale. An alternative API calling sequence
can avoid this exception, but it is not used in the reported experiments.
Neither zero nor the ensemble's minimum estimate of one is substituted for
the failures; accuracy aggregates exclude them and speed-ups use only
mutually successful queries.

PRICE on TPC-DS SF 1 now follows the original statistics-to-features-to-model
sequence with supplied column metadata, replacing the historical adaptation.
The artifact explicitly requires users to supply this metadata for new
databases. Numeric histograms and categorical summaries are selected from
schema semantics, without tuning against query errors. Original Python
sources are verified unchanged and all 120 queries complete CE and E2E.
This is a transfer of the published checkpoint to the canonical TPC-DS
workload, not a reproduction of a published TPC-DS experiment. The common
E2E wrapper retains online PostgreSQL estimated inputs and shared-optimizer
DuckDB execution; it does not reproduce native PilotScope/PostgreSQL E2E.
Preprocessing includes database loading and ANALYZE as well as the original
statistics construction; the published checkpoint's pretraining cost is
not measured. Similar accuracy to the earlier adapted result does not
make the preprocessing or inference pipelines interchangeable.
Where original construction cannot run, marked historical adaptations remain
exploratory evidence. Missing FLAT artifacts and limited relational integration of SumRDF must not be interpreted as theoretical limitations of the methods.

\subsection{Storage and Preprocessing}
CC retains its historical cap based on the uncompacted Block state;
competing baselines retain their original configurations. Over-cap models
are explicitly marked against this historical cap. Block, WA, and CC now
use identical mapping compaction and packed serialization. Samples, weights,
full-domain block sizes, and retained conditional summaries are unchanged.
CC is larger than compact Block on every evaluated dataset; its additional
counts are especially costly on full IMDb. This storage comparison isolates
the count overhead from the earlier representation advantage. It is not a
new comparison at the compact Block budget. Peak training memory and runtime
caches remain distinct from the serialized-state metric.

Fresh original transfers include full upstream statistics/model construction,
not just model loading. Existing C++ states retain their validated measurements and build costs;
historical baseline measurements retain their original boundaries. Unknown
pretraining, planner-metadata construction or isolated DuckDB statistics
costs are not treated as zero. Close preprocessing differences should not be
interpreted as controlled speed-ups across these differing cohorts.

\subsection{Accuracy versus End-to-End Performance}
The five-metric tables and paired speed-up tables answer different questions.
A low mean E2E over a small successful subset does not imply superiority over
a method completing the whole workload. We pair identical query instances
and report matched counts, geometric mean, median and P95 ratios. Better
full-query q-error need not produce a better join order: the optimizer also
uses subplan estimates and a simplified cumulative-cardinality objective,
while execution can dominate the total. Reusing validated C++ measurements does not make the different baseline
measurement cohorts simultaneous.

\input{block_point_cc_comparison_discussion.tex}

\subsection{Limits and Research Positioning}
All main E2E rows use the common optimizer and DuckDB rather than each
paper's native optimizer. Separate native PRICE results have different
boundaries. Multiple seeds, independent workloads, controlled repeated
cross-system timing and a broader SQL workload remain necessary for strong
publication claims about close differences. Full-workload WA results include
queries whose filters supplied sampling contexts; odd-index results do not
remove shared-template effects.

FactorJoin already combines conditional single-table distributions through
a factor graph and considers different local estimators. Explicit grouped
counts and sample fallback alone are not a novel factorization principle.
To isolate a contribution, comparisons should hold partitions and aggregation
fixed while varying the count provider, then hold counts fixed while varying
partition construction and join aggregation. The present results characterize
a practical accuracy, storage and latency trade-off, not universal superiority.
'''
    (location('paper_output')/'block_point_results_discussion.tex').write_text(discussion)
    print('Wrote evidence-derived discussion and seven-dataset report.')

if __name__ == '__main__':
    main()
