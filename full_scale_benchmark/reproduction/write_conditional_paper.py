"""Regenerate manuscript tables from verified, full-workload experiment artifacts.

No experiments are run. Every timing ratio pairs successful identical queries.
"""
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

import numpy as np

from repro_paths import ROOT, location, artifact_path, executable, settings, configure
configure()

sys.path.insert(0, str(ROOT / 'full_scale_benchmark'))
from write_paper_results import DATASETS, NAMES, executions, num, table
from report_sampling_ablation import distribution

RESULTS = location('results')
OUT = location('paper_output')
VARIANTS = ('block', 'workload_block', 'conditional')
LABELS = dict(NAMES, block='Ours: Block', workload_block='Ours: WA', conditional='Ours: CC')


def read_verified(meta):
    path = artifact_path(meta['source'])
    if not path.is_absolute():
        path = ROOT / path
    assert hashlib.sha256(path.read_bytes()).hexdigest() == meta['sha256'], path
    return json.loads(path.read_text())


def main():
    other = json.loads(location('other_comparison').read_text())
    imdb = json.loads(location('imdb_comparison').read_text())
    previous = json.loads(location('legacy_sources').read_text())['records']
    lines = [r'\clearpage', r'\onecolumn', r'\section{Experimental Results}',
             r'\label{sec:baseline-experiments}', r'\begingroup\small\linespread{0.96}\selectfont',
             r'\input{block_point_experiment_protocol.tex}', r'\endgroup']
    from write_price_native_paper import main as write_price_native
    manifest = {}
    compact_path = settings()['paths'].get('mapping_compaction')
    compaction = json.loads(artifact_path(compact_path).read_text()) if compact_path else {}
    if compaction:
        from write_compaction_report import main as write_compaction_report
        write_compaction_report()
        lines.append(r'\input{block_point_mapping_compaction.tex}')
    for ds, title, total in DATASETS:
        if ds == 'imdb_full':
            metas = imdb['sources']
            metrics = {r['method']: r.copy() for r in imdb['results']['All 70 queries']['metrics']}
            budget = 31766321
        else:
            entry = other['results'][ds]
            budget = entry['budget_bytes']
            rename = {'conditional_budget': 'conditional'}
            metas = {rename.get(s['method'], s['method']): s for s in other['sources']
                     if s['dataset'] == ds and s['method'] != 'conditional_unlimited'}
            metrics = {rename.get(r['method'], r['method']): r.copy() for r in entry['metrics']
                       if r['method'] != 'conditional_unlimited'}
            metas['workload_block'] = next(s for s in previous if s['dataset'] == ds and s['method'] == 'ours')
        override_path = location('overrides')
        if override_path.exists():
            for method, override in json.loads(override_path.read_text()).get(ds, {}).items():
                metas[method] = override['source']
                metrics[method] = override['metrics']
        if metas.get('deepdb',{}).get('track') == 'original_relationship_transfer':
            metas.pop('deepdb_interpreted',None)
            metrics.pop('deepdb_interpreted',None)
        records = {m: read_verified(s) for m, s in metas.items() if s.get('source')}
        reference = {r['index']: r for r in records['conditional']['rows']}
        assert len(reference) == total
        observations = {}
        for method, d in records.items():
            cached = metas[method].get('track') == 'accuracy_only_cached_pg'
            rows = d['datasets']['imdb' if ds == 'imdb_full' else ds]['rows'] if cached else d['rows']
            good = [r for r in rows if r.get('estimate') is not None]
            for r in good:
                ref = reference[r['index']]
                assert r['truth'] == ref['truth'], (ds, method, r['index'])
                assert r['sql_equivalence_verified'] if cached else r['sql'] == ref['sql']
            observations[method] = good
            if method == 'workload_block' and ds != 'imdb_full' and metas[method].get('track') != 'validated_cpp_retimed':
                assert 'workload-block' in d['metrics']['config']
                times = executions(d)
                q = distribution(good)
                metrics[method] = dict(ce_ms=1000 * statistics.median(r['estimation_seconds'] for r in good),
                    preprocessing_seconds=d['metrics']['adapter_build_wall_seconds'],
                    state_mib=d['metrics']['serialized_state_bytes'] / 2**20,
                    q50=q['p50'], q95=q['p95'], e2e_ms=1000 * statistics.mean(times.values()),
                    ce_coverage=len(good), e2e_coverage=len(times))
        storage_evidence = compaction.get(ds, {})
        for mode, evidence in storage_evidence.items():
            assert evidence['source_result_sha256'] == metas[mode]['sha256']
            assert evidence['estimates_bit_identical']
            metrics[mode]['state_mib'] = evidence['after_bytes'] / 2**20
        order = list(VARIANTS) + [m for m in metrics if m not in VARIANTS]
        def label(m):
            name = LABELS[m]
            if m == 'deepdb' and metas[m].get('track') in ('original_rdc_transfer', 'validated_original_rdc_stats'):
                return 'DeepDB (RDC)'
            if m == 'deepdb' and ds == 'imdb_full':
                return 'DeepDB (RDC, C++)'
            if m == 'deepdb_interpreted':
                return 'DeepDB (RDC, Python)'
            if m == 'deepdb' and metas[m].get('track') in ('older_adapted_fallback', 'validated_original_rdc_stats', 'original_relationship_transfer'):
                name = 'DeepDB'
            return name + (r'$^{\dagger}$' if metas[m].get('track') == 'older_adapted_fallback' else '')
        lines += [r'\clearpage', r'\subsection{' + title + '}', r'\label{sec:results-' + ds + '}',
                  f'All {total} queries are included. The historical, uncompacted Block synopsis sets a {budget / 2**20:.3f} MiB '
                  r'cap for CC. Block and WA retain up to 8,192 rows/table.']
        if ds == 'stats' and metas['bayescard'].get('track') == 'validated_original_constructor_fix':
            lines.append(r'BayesCard uses the original STATS notebook pipeline with the documented '
                         r'fresh-set constructor fix, replacing the older 131-query adapted result. '
                         r'Its parser, planner and inference algorithms are unchanged.')
        if ds == 'stats' and metas['deepdb'].get('track') == 'validated_original_rdc_stats':
            lines.append(r'The original RDC-based DeepDB run with a supplied STATS schema is retained. '
                         r'Its timings and the C++ timings retain their validated source cohorts. '
                         r'An additional relationship-strategy row, when present, is a separate upstream '
                         r'configuration and does not replace the original RDC result.')
            lines.append(r'The literal DeepDB artifact retains an audited inner/full-outer normalization '
                         r'mismatch (see discussion). Its accuracy gap is not evidence of superiority '
                         r'over correctly normalized DeepDB.')
        transferred=[m for m in metrics if metas[m].get('track') in ('original_schema_transfer','original_relationship_transfer')]
        if transferred:
            lines.append(r'Updated original-source transfers: ' + ', '.join(label(m) for m in transferred) + r'. Schemas and data transport are supplied; upstream training and inference algorithms are retained. These are configuration transfers, not claims of reproducing a published experiment on this dataset. Coverage includes upstream failures.')
        if 'factorjoin' in transferred:
            configuration=records['factorjoin']['metrics']['config'].split(';')[0].replace('_',r'\_')
            lines.append(r'FactorJoin configuration in this row: \texttt{' + configuration + r'}.')
            if records['factorjoin']['metrics'].get('adapter_policy')=='factorjoin_return_one_pair_views_v1':
                lines.append(r'The adapter preserves the original return-one rejection behavior for parser/decoder sentinels, including singleton optimizer subplans. FactorJoin source files, training and inference functions are unchanged. All queries are rerun; successful estimates from the previous cohort are identical.')
                if records['factorjoin']['metrics'].get('pair_bucket_views'):
                    if ds=='financial':
                        lines.append(r'Financial additionally prepares all three two-key views of the three-key disp table through the original statistics API, using byte-identical original bins. Inference selects the view for the active key pair. Independent grouped-count checks validate these statistics; their construction and serialized state are charged to this row.')
                    else:
                        views=records['factorjoin']['metrics']['pair_bucket_views']
                        lines.append(f'The adapter prepares all {views} schema key-pair views for tables declaring more than two join keys, through the original statistics API and byte-identical original bins. '+r'Inference selects the active pair. Independent grouped-count checks validate these statistics; construction and serialized views are charged to this row.')
        if records.get('lpbound',{}).get('metrics',{}).get('numeric_encoding')=='rank':
            lines.append(r'LpBound uses exact ordered-domain integer transport: join roles share dictionaries, unseen literals map to gaps, and NULLs are preserved. All queries complete CE and E2E. Original statistics and inference source are unchanged; dictionary construction and serialized dictionaries are charged. Independent connected-subquery count audits verify equivalent semantics. The existing 60-second LpBound execution limit is retained; no timeout occurred.')
        if records.get('bayescard',{}).get('metrics',{}).get('attribute_type_policy'):
            lines.append(r'BayesCard receives a complete attribute-type dictionary through its public training API: numerical order dates are continuous at both TPC-H scales; all other entries retain upstream type-detection defaults. No upstream Python source is changed. This avoids the categorical/continuous discretization assertion at SF 0.01. Both scales retain 51/53 CE and E2E coverage. The failed queries (zero-based indices 48 and 52) both have zero true cardinality: their supplier account-balance predicates exceed the observed domain. The original decode-then-infer calling sequence is retained; its empty-support handling raises an exception (see discussion). No API workaround or replacement prediction is used. Earlier adapted SF 0.01 and automatically typed SF 0.1 results are superseded. Timings retain separate measurement cohorts.')
        if records.get('price',{}).get('metrics',{}).get('column_metadata_kind')=='supplied_schema':
            lines.append(r'PRICE uses supplied schema metadata and unchanged original statistics generators, feature extraction, padding and published checkpoint. All canonical numeric columns receive histograms; declared categorical columns additionally receive discrete summaries, using the overlapping lists supported by the original artifact. Metadata is fixed without query-error tuning. The original statistics-to-features-to-model sequence is retained. '
                + f"CE/E2E coverage is {metrics['price']['ce_coverage']}/{metrics['price']['e2e_coverage']} out of {total}. "
                + r'E2E uses the shared optimizer and DuckDB, with online PostgreSQL estimated inputs; this is not the native PilotScope/PostgreSQL experiment. Preprocessing includes data conversion, PostgreSQL loading/ANALYZE and original statistics construction. Published neural pretraining is excluded, not treated as zero. State includes statistics, checkpoint and exported PostgreSQL statistics, excluding base data and unisolated runtime overhead.')
            if ds=='financial':
                lines.append(r'The corrected metadata covers date, district a11 and client birth\_number, eliminating all 90 missing-histogram failures of the preceding original-source transfer. All 106 queries complete three CE and E2E repetitions. No upstream source is changed.')
            if ds.startswith('tpch_'):
                lines.append(r'The corrected metadata adds order-date histograms and permits the original histogram path for discount ranges. Coverage rises from 22/53 to 50/53. Original feature assertions remain for zero-based queries 24 (zero histogram selectivity), 48 and 52 (normalized ranges outside accepted bounds). These are CE failures, not timeouts, and receive no replacement estimate. All 50 supported queries complete three E2E repetitions. No upstream source is changed.')
            if ds in ('financial','tpch_0.01','tpch_0.1'):
                lines.append(r'The 300-second timeout and no-retry policy are retained: a censored query contributes 300 seconds to means, medians, quantiles and paired ratios; a quantile selecting it displays $>5\,\mathrm{min}$. No query in these new runs was censored. CC ratios use the new PRICE cohort and the retained CC cohort, paired on successful identical queries.')
        if any(s.get('track')=='original_relationship_transfer' for s in metas.values()):
            lines.append(r'DeepDB (relationship) uses the original relationship-ensemble construction with a one-million-row sample cap per relationship. DeepDB (RDC) is a separate construction using the published RDC settings and the original database-count branch. The earlier database-free RDC failure is not filled with relationship estimates; both configurations are now reported separately. Relationship population sizes are checked independently.')
        if metas.get('deepdb', {}).get('track') == 'original_rdc_transfer':
            lines.append(r'The RDC pipeline retains the upstream normalization mismatch: the database branch supplies inner-join counts to models trained on full-outer samples. No correction is applied. The original training COUNT SQL is executed by DuckDB. Upstream source changes are limited to the previously documented pandas index-name compatibility fix.')
            if ds=='tpcds':
                lines.append(r'RDC construction did not complete locally: the original join sampler reached an observed 81.8 GB memory footprint on the 24 GB machine while copying the first multi-table sample, before downsampling. The run was stopped; no RDC inference synopsis, accuracy, latency, or E2E result is reported. CE/E2E coverage is 0/120. The relationship row remains an independent completed configuration, not a replacement for this failure.')
            if ds.startswith('tpch_'):
                lines.append(r'The projected TPC-H schema is disconnected. The original RDC pipeline is run independently on each connected component, with its settings and calling sequence unchanged; a minimal wrapper routes each query to its component. The original whole-schema sampler does not terminate on this input. No cross-component query or synthetic relationship is introduced.')
        rows = []
        for method in order:
            r = metrics[method]
            vals = [num(r.get(k)) for k in ('ce_ms', 'preprocessing_seconds', 'state_mib', 'q50', 'q95', 'e2e_ms')]
            if r.get('state_mib') is not None and r['state_mib'] > budget / 2**20 + 1e-10:
                vals[2] += r'$^{+}$'
            cov = lambda k: '--' if r.get(k) is None else str(r[k])
            rows.append(' & '.join([label(method), *vals, cov('ce_coverage') + '/' + cov('e2e_coverage')]) + r' \\')
        lines += table(title + ': five metrics on the full workload. Coverage is CE/E2E out of '
                       + str(total) + r'. $^{+}$ denotes state above the historical Block cap; unknown state is not zero.',
                       'tab:metrics-' + ds, 'lrrrrrrr',
                       r'Method & CE (ms) & Prep. (s) & MiB & $q_{50}$ & $q_{95}$ & E2E (ms) & CE/E2E', rows)
        note = (r'\par\smallskip\begin{minipage}{\linewidth}\small '
                r'$^{\dagger}$: earlier adapted pipeline, not an original-system reproduction. '
                r'E2E covers each method-specific successful subset. '
                + (r'The new PRICE run retains timeouts at 300 s. ' if ds in ('stats', 'imdb_full') else '')
                + r'Baseline configurations are retained, not retuned to the cap.\end{minipage}')
        lines.insert(len(lines) - 1, note)
        speedrows = []
        speeddata = {}
        for method in order:
            cells = []
            speeddata[method] = {}
            for target in VARIANTS:
                if method not in records or metas[method].get('track') == 'accuracy_only_cached_pg':
                    cells.append('--'); continue
                a, b = executions(records[method]), executions(records[target])
                ids = sorted(a.keys() & b.keys())
                if not ids:
                    cells.append('--'); continue
                ratios = [a[i] / b[i] for i in ids]
                s = dict(matched=len(ids), arithmetic_mean=statistics.mean(ratios),
                         geometric_mean=math.exp(statistics.mean(map(math.log, ratios))),
                         median=float(np.median(ratios)), p95=float(np.quantile(ratios, .95)),
                         p99=float(np.quantile(ratios, .99)), pairs=[dict(index=i, speedup=a[i]/b[i]) for i in ids])
                speeddata[method][target] = s
                cells.append(' / '.join(num(s[k]) for k in ('geometric_mean', 'median', 'p95')))
            if all(c == '--' for c in cells):
                continue
            matched = next(iter(speeddata[method].values()))['matched']
            assert all(s['matched'] == matched for s in speeddata[method].values())
            speedrows.append(' & '.join([label(method), str(matched), *cells]) + r' \\')
        speed_table = table(title + ': per-query E2E speed-ups. Each cell is geometric mean / median / P95 '
                       r'of comparator time divided by the column variant time. '
                       r'Values above one favor that variant; self-comparisons are one. '
                       r'Cross-cohort ratios are descriptive, not controlled timing improvements.',
                       'tab:speed-' + ds, 'lrlll',
                       r'Comparator & Matched $n$ & Ours: Block & Ours: WA & Ours: CC', speedrows)
        lines.append(r'\input{block_point_cc_comparison_' + ds + '.tex}')
        if ds in ('stats', 'imdb_full') and metas['price'].get('track') == 'original_shared_duckdb':
            shared = json.loads((location('shared_price') / 'summary.json').read_text())['datasets'][ds]
            quant = lambda name: r'$>5\,\mathrm{min}$' if shared['e2e_latency_seconds'][name]['censored'] else f"{shared['e2e_latency_seconds'][name]['seconds']:.3f}"
            lines += [r'\par\noindent\begin{minipage}{\linewidth}',
                r'\paragraph{PRICE with the shared optimizer and DuckDB.}',
                r'Original statistics and online PG EXPLAIN features use the canonical snapshot, including all original filters. PG supplies only the required model input and estimated singleton counts. DuckDB executes and verifies the selected plans. These are full online measurements; neural pretraining is excluded. CC is measured in a separate cohort.',
                r'\begin{center}\small\begin{tabular}{lrrrrrr}\toprule',
                r'Completed & Capped & E2E mean (s) & P50 & P95 & P99 & Max \\ \midrule',
                f"{shared['metrics']['completed_queries']}/{total} & {shared['metrics']['censored_queries']} & {shared['e2e_300_capped_mean_seconds']:.3f} & " + ' & '.join(quant(p) for p in ('p50', 'p95', 'p99', 'max')) + r' \\',
                r'\bottomrule\end{tabular}\end{center}',
                r'Uncensored cells are seconds. Query times are medians of three repetitions. A timeout stops further repetitions and contributes 300 seconds to every aggregate; nearest-rank quantiles selecting a censored query display $>5\,\mathrm{min}$. No timeout retries are made.',
                r'\end{minipage}']
        # Retain the manuscript's secondary held-out accuracy view, updating all variants.
        heldrows = []
        for method in order:
            good = [r for r in observations.get(method, []) if r['index'] % 2]
            if good:
                q = distribution(good)
                heldrows.append(' & '.join([label(method), str(len(good)), num(q['p50']), num(q['p95'])]) + r' \\')
        lines += table(title + ': secondary odd-index accuracy view. WA construction uses even-index '
                       r'filters; shared templates remain. Main comparisons above use the full workload.',
                       'tab:heldout-' + ds, 'lrrr', r'Method & CE coverage & $q_{50}$ & $q_{95}$', heldrows)
        if ds in ('stats', 'imdb_full'):
            native_ds = 'imdb' if ds == 'imdb_full' else ds
            lines.append(r'\input{block_point_price_native_' + native_ds + '.tex}')
        manifest[ds] = dict(sources=metas, metrics=metrics, speedups=speeddata, budget_bytes=budget, storage_evidence=storage_evidence)
    lines += [r'\clearpage', r'\subsection{Notes on Restored Adapted Results}',
              r'\label{sec:exploratory-baselines}',
              r'The $^{\dagger}$ rows retain earlier adaptations where an original pipeline is unavailable. '
              r'Custom schema/model handling, adapted PRICE features and a relational-to-RDF SumRDF '
              r'extension are not faithful reproductions of the original systems. Source SQL and truths '
              r'are checked against the common workload. Coverage gaps describe these integrations, '
              r'not impossibility for the underlying approaches. Their matched-query speed-ups are '
              r'explicitly historical comparisons; timing protocols and preprocessing boundaries differ. '
              r'PRICE on STATS and full IMDb now uses the original checkpoint, rebuilt original statistics and online PG features with the shared optimizer and DuckDB; all five metrics are measured. Separate native PostgreSQL execution results remain labelled. FLAT remains unavailable. '
              r'The source hashes, all three speed-up denominators, and per-query ratios are in '
              r'\code{full_scale_benchmark/results/conditional_paper_sources.json}.',
              r'\clearpage', r'\twocolumn', r'\input{block_point_results_discussion.tex}']
    (OUT / 'block_point_baseline_results.tex').write_text(('\n'.join(lines) + '\n').replace(r'\tabcolsep}{3pt}', r'\tabcolsep}{2.5pt}'))
    location('selected_sources').write_text(json.dumps(manifest, indent=2) + '\n')
    from report_cc_baselines import main as write_cc_comparison
    write_cc_comparison()
    write_price_native()
    print('Verified seven full workloads; wrote three-variant metrics, speed-ups and held-out tables.')


if __name__ == '__main__':
    main()
