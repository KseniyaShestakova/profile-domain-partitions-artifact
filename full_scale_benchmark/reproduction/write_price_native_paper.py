"""Publish completed native PRICE runs without mixing executor and shared E2E times."""
import hashlib
import json
from pathlib import Path
from repro_paths import ROOT, location, artifact_path, executable, settings, configure
configure()

SOURCE = location('native_price') / 'summary.json'
OUT = location('paper_output')

def main():
    summary = json.loads(SOURCE.read_text())
    comparisons = json.loads((location('cc_comparison')).read_text())
    manifest = {'source': str(SOURCE), 'sha256': hashlib.sha256(SOURCE.read_bytes()).hexdigest(), 'datasets': {}}
    for dataset, title in [('stats', 'STATS-CEB'), ('imdb', 'Full IMDb / JOB-light')]:
        d = summary['datasets'][dataset]
        assert len(d['per_query_summary_values']) == d['queries']
        assert sum(x['censored'] for x in d['per_query_summary_values']) == d['censored_queries']
        mean = sum(x['seconds'] for x in d['per_query_summary_values']) / d['queries']
        assert abs(mean-d['mean_executor_seconds']) < 1e-9
        quant = lambda p: r'$>5\,\mathrm{min}$' if d['quantiles'][p]['censored'] else f"{d['quantiles'][p]['seconds']:.3f}"
        lines = [r'\paragraph{PRICE: original native PostgreSQL execution.}',
            r'This additional experiment uses the published checkpoint with PilotScope cardinality injection into PostgreSQL 13.1, offline predictions and exact single-table cardinalities. Times below measure executor time only; they exclude online estimation and planning. They are not interchangeable with the shared DuckDB E2E column above. The separately labelled ratios below compare complete experimental configurations, not estimator quality.',
            r'\begin{center}\small\begin{tabular}{lrrrrrr}\toprule',
            r'Completed & Timeouts & Mean (s) & P50 & P95 & P99 & Max \\ \midrule',
            f"{d['complete_queries']}/{d['queries']} & {d['censored_queries']} & {mean:.3f} & {quant('50')} & {quant('95')} & {quant('99')} & {quant('100')}" + r' \\',
            r'\bottomrule\end{tabular}\end{center}',
            r'Uncensored cells are seconds. Completed-query times are means of repeated executions; workload quantiles use empirical nearest ranks. A timeout contributes exactly 300 seconds to every mean and quantile calculation; cells selecting a censored observation display $>5\,\mathrm{min}$. The capped mean is a lower-bound summary, not the unknown mean completion time. No timeout retries were launched.']
        if dataset == 'stats':
            lines += [r'The three timed-out queries have zero-based indices 57, 119 and 121; query 112 completed. All 143 completed counts match the common workload. One published feature subquery for query 134 omitted \code{comments.score = 0}; its features were regenerated with the live predicate restored and the original join tree retained.']
        else:
            lines += [r'All 70 queries completed and injection preserved the native result counts. Six native counts differ from the common snapshot (indices 11, 13, 25, 27, 29 and 49); these were audited against uninjected execution, leaving 64/70 exact common-truth matches. This audit is distinct from the seven previously documented published-label mismatches.',
                r'All six differences are explained exactly by one title: ID 2522636 has production year 2010 in the raw PostgreSQL import and NULL in the canonical projection. A temporary-view check restored only that year and reproduced all six native counts; neither database was modified. These six queries are excluded from paired cross-engine ratios.',
                r'One query-59 repetition reported an executor interval exceeding its enclosing client interval and was excluded from the quality-filtered timing summary; the other two repetitions remain. The raw workload mean is 8.092 seconds, versus 7.842 seconds after this documented exclusion. Raw measurements are retained.']
        lines += [r'These historical native results are separate from the new PRICE shared-optimizer/DuckDB row, which measures all five metrics with fresh canonical statistics and online PG features. Original neural pretraining was not rerun.']
        comparison = comparisons['datasets']['imdb_full' if dataset == 'imdb' else dataset]['native_price_cc_ratio']
        prefix = r'$\geq$' if comparison['is_lower_bound'] else ''
        lines += [r'\paragraph{Descriptive cross-engine ratio against CC.}',
                  r'The numerator is native PRICE executor time; the denominator is CC estimation, shared optimizer search and DuckDB execution. These different engines, physical schemas and timing boundaries do not isolate an estimator speed-up. Ratios above one favor the measured CC configuration only.',
                  r'\begin{center}\small\begin{tabular}{lrrrrr}\toprule',
                  r'Configuration ratio & Matched $n$ & Capped $n$ & Geom. & Median & P95 \\ \midrule',
                  'PRICE native / CC & ' + str(comparison['matched']) + ' & ' + str(comparison['censored_pairs']) + ' & ' + ' & '.join(prefix + f"{comparison[k]:.3f}" for k in ('geometric_mean', 'median', 'p95')) + r' \\',
                  r'\bottomrule\end{tabular}\end{center}']
        if comparison['is_lower_bound']:
            lines.append(r'The three 300-second substitutions make the displayed capped ratios lower-bound summaries. Completed executions and censored observations are retained on the full 146-query set; no timed-out query is assigned zero time or removed.')
        split = lines.index(r'\paragraph{Descriptive cross-engine ratio against CC.}')
        def block(content):
            return r'\par\noindent\begin{minipage}{\linewidth}' + '\n' + '\n'.join(content) + '\n' + r'\end{minipage}' + '\n'
        (OUT / f'block_point_price_native_{dataset}.tex').write_text(block(lines[:split]) + r'\par\medskip' + '\n' + block(lines[split:]))
        manifest['datasets'][dataset] = {k:d[k] for k in ('queries','complete_queries','common_truth_verified_queries','censored_queries','timeout_indices','mean_executor_seconds','quantiles')}
        manifest['datasets'][dataset]['native_price_cc_ratio'] = comparison
    (location('results') / 'paper_native_sources.json').write_text(json.dumps(manifest,indent=2)+'\n')

if __name__ == '__main__':
    main()
