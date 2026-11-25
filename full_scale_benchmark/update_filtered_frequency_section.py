"""Generate the four-dataset local-provider comparison from preserved evidence.

Run after other clean-manuscript generators. No benchmarks are run.
"""
from pathlib import Path
import hashlib
import json
import re
import shutil
import statistics

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
BACKUP = OUT / 'before_filtered_frequency_20261125'
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial')
LABELS = ('STATS-CEB', r'IMDb 1\%', 'Full IMDb', 'Financial')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quantile(values, p):
    a = sorted(values)
    position = (len(a) - 1) * p
    i = int(position)
    return a[i] + (a[min(i + 1, len(a) - 1)] - a[i]) * (position - i)


def fmt(value):
    return f'{value:.3f}' if abs(value) < 10000 else f'{value:.0f}'


def main():
    BACKUP.mkdir(exist_ok=True)
    active = ['main.tex', 'prep_tables.tex', 'accuracy_tables.tex',
              'e2e_tables.tex', 'tpc_tables.tex', 'wa_appendix_tables.tex']
    for name in active:
        if not (BACKUP / name).exists():
            shutil.copy2(OUT / name, BACKUP / name)
    pdf_backup = BACKUP / 'before.pdf'
    if not pdf_backup.exists():
        shutil.copy2(ROOT / 'output/pdf/profile_partitions_clean.pdf', pdf_backup)
    selection_path = ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json'
    comparison_path = ROOT / 'output/pdf/vldb_paper/cc_baseline_comparison.json'
    selection = json.loads(selection_path.read_text())
    comparison = json.loads(comparison_path.read_text())
    rows = []
    for ds in DATASETS:
        identities = None
        for method, label in (('conditional', 'CC+sampling'), ('block', 'Sampling only')):
            meta = selection[ds]['sources'][method]
            source = Path(meta['source'])
            if not source.is_absolute():
                source = ROOT / source
            assert sha(source) == meta['sha256'], source
            rec = json.loads(source.read_text())
            ids = [(r['index'], r['sql'], r['truth']) for r in rec['rows']]
            if identities is None:
                identities = ids
            assert identities == ids
            assert all(r.get('estimate') is not None and r.get('estimation_seconds') is not None
                       for r in rec['rows'])
            q = [max(max(float(r['estimate']), 1) / max(float(r['truth']), 1),
                     max(float(r['truth']), 1) / max(float(r['estimate']), 1))
                 for r in rec['rows']]
            metrics = next(r['metrics'] for r in comparison['datasets'][ds]['rows']
                           if r['method'] == method)
            assert abs(statistics.mean(q) - metrics['accuracy']['mean']) < 1e-8
            rows.append(dict(dataset=ds, method=method, label=label, queries=len(q),
                source=str(source.relative_to(ROOT)), sha256=sha(source),
                build_seconds=rec['metrics']['preprocessing_seconds'], state_mib=metrics['state_mib'],
                mean_ce_ms=statistics.mean(r['estimation_seconds'] * 1000 for r in rec['rows']),
                q_mean=statistics.mean(q), q_median=quantile(q, .5),
                q_p95=quantile(q, .95), q_p99=quantile(q, .99)))
    lines = [r'\begin{minipage}{\textwidth}\centering\small\setlength{\tabcolsep}{4pt}',
        r'\captionof{table}{Filtered frequency estimation strategies on four real-data workloads. CC+sampling adds conditional summaries to the same block-stratified sampling fallback; Sampling only is the former Block configuration. State measures compact serialized inference bytes. Build time measures native synopsis construction; its boundary is described in the text.}\label{tab:filtered-frequency}',
        r'\fitwidth{\textwidth}{\begin{tabular}{lrrrrrrr}\toprule',
        r' & & & & \multicolumn{4}{c}{q-error}\\',
        r'Strategy & Build time (s) & State (MiB) & Mean CE (ms) & Mean & Median & P95 & P99\\\midrule']
    keys = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')
    for i, (ds, label) in enumerate(zip(DATASETS, LABELS)):
        if i:
            lines.append(r'\midrule')
        count = next(r['queries'] for r in rows if r['dataset'] == ds)
        lines += [r'\multicolumn{8}{l}{\textbf{' + label + f' ({count} queries)' + r'}}\\*', r'\midrule']
        for row in (r for r in rows if r['dataset'] == ds):
            lines.append(' & '.join([row['label'], *(fmt(row[k]) for k in keys)]) + r' \\')
    lines.append(r'\bottomrule\end{tabular}}\end{minipage}')
    (OUT / 'filtered_frequency_tables.tex').write_text('\n'.join(lines) + '\n')
    for name in active:
        p = OUT / name
        text = p.read_text()
        # Relocate the Block baseline out of all older comparison tables.
        text = re.sub(r'^Block & .*\n', '', text, flags=re.M)
        p.write_text(text)
    main_path = OUT / 'main.tex'
    text = main_path.read_text()
    text = text.replace('The main comparison includes Block and CC.',
        r'The main comparison uses CC; Section~\ref{sec:filtered-frequency} separately compares it with sampling only.')
    text = text.replace('Table~\\ref{tab:prep} separates native construction time',
        'Table~\\ref{tab:prep} separates construction time')
    text = text.replace('On full IMDb, compact Block and CC occupy 1.733 and 24.456 MiB. CC\'s joint dictionaries dominate the difference.',
        r'On full IMDb, CC occupies 24.456 MiB, largely due to joint dictionaries; Section~\ref{sec:filtered-frequency} quantifies the additional space relative to sampling only.')
    text = text.replace('Full IMDb exposes rare-filter sensitivity: Block gives median/P95/P99 q-errors 1.128/705.600/515962, while CC gives 1.072/1.826/15.68. Their median CE times are 0.094 and 0.011 ms. CC replaces some sample-based local counts, not the final within-cell approximation.',
        r'On full IMDb, CC achieves median/P95/P99 q-errors 1.072/1.826/15.68 with median CE time 0.011 ms. Section~\ref{sec:filtered-frequency} isolates the effect of conditional summaries relative to sampling only.')
    text = text.replace('On STATS, Block and CC have the same displayed median/P95/P99 q-errors 1.153/3.244/13.57. Increasing exact-count coverage also need not monotonically improve query error, because sampling error can cancel smoothing error. ', '')
    if '% FILTERED_FREQUENCY_START' in text:
        start = text.index('% FILTERED_FREQUENCY_START')
    else:
        start = text.index(r'\subsection{Choosing the Local Count Provider}') if r'\subsection{Choosing the Local Count Provider}' in text else text.index(r'\subsection{Filtered Frequency Estimation Strategies}')
    end = text.index(r'\subsection{Limits and Reproducibility}', start)
    section = r'''% FILTERED_FREQUENCY_START
\clearpage
\twocolumn[{\input{filtered_frequency_tables.tex}\par\vspace{1em}}]
\subsection{Filtered Frequency Estimation Strategies}\label{sec:filtered-frequency}
Table~\ref{tab:filtered-frequency} compares conditional counts with sampling fallback (\emph{CC+sampling}) against \emph{Sampling only} for filtered frequencies within each bucket. Both use degree-preserving profile partitions, at most 64 blocks/domain, 8,192 sampled rows/table, and seed 17, retaining all 392 queries. CE and q-error follow the earlier protocol. Build time is the first native construction: domain statistics, profiles, fitting, sampling, materialization and optional conditional summaries. Source encoding, startup, serialization/loading and later offline compaction are excluded. Separate builds retain run variation in shared stages.

The strongest space--accuracy trade-off appears on full IMDb. CC+sampling occupies 24.456 MiB versus 1.733 MiB for Sampling only, approximately 14.1 times as much state. In return, mean q-error falls from 19,119 to 1.708, P95 from 705.600 to 1.826, and P99 from 515,962 to 15.680. The smaller median improvement, from 1.128 to 1.072, indicates that summaries primarily eliminate severe rare-filter errors. Summing preaggregated counts also reduces mean CE latency from 0.094 to 0.011 ms. Native construction time increases from 4.804 to 5.921 s, about 23.3\% more, including 0.991 s spent constructing conditional summaries.

On IMDb 1\%, state increases by 10.3\%, from 1.425 to 1.572 MiB. Mean q-error improves from 1.218 to 1.152, with lower tail errors, and mean CE falls from 0.090 to 0.011 ms. Native construction totals both round to 0.131 s.

On STATS-CEB and Financial, additional state of about 2.1\% and 4.5\% leaves median and tail q-errors unchanged at the displayed precision. Native construction increases from 0.919 to 0.972 s and from 0.176 to 0.194 s, respectively. Summaries accelerate CE with little accuracy benefit here, making sampling only attractive under a tighter space budget.

CC+sampling spends additional construction work and space to improve filter robustness and often CE latency. Gains depend on summary coverage of filters that sampling represents poorly. Supported local factors lose their sampling error, but the final within-bucket approximation remains. Exact local counts need not improve every realized join estimate: sampling fluctuation can cancel partition approximation error.

'''
    main_path.write_text(text[:start] + section + text[end:])
    audit = dict(selection_sha256=sha(selection_path), comparison_sha256=sha(comparison_path),
        datasets=list(DATASETS), rows=rows, experiments_rerun=False,
        build_boundary='First native preprocessing_seconds: domain statistics, profiles, fitting, sampling, materialization and optional conditional summaries; excludes source encoding, startup, serialization/loading and later offline compaction',
        state_boundary='Compact serialized state from preserved paper comparison',
        quantiles='Linear interpolation at (n-1)*p; floor estimates and truths at one')
    (OUT / 'filtered_frequency_audit.json').write_text(json.dumps(audit, indent=2) + '\n')
    if (OUT / 'filtered_frequency_policy.json').exists():
        from integrate_memory_matched_frequency import apply
        apply()
    print('Generated eight rows over four datasets and removed Block rows from older tables.')


if __name__ == '__main__':
    main()
