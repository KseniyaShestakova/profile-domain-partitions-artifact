"""Integrate the fresh byte-matched local-frequency campaign into the clean paper."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial')
LABELS = ('STATS-CEB', r'IMDb 1\%', 'Full IMDb', 'Financial')


def fmt(value):
    return f'{value:.3f}' if abs(value) < 10000 else f'{value:.0f}'


def apply():
    policy = json.loads((OUT / 'filtered_frequency_policy.json').read_text())
    if policy.get('experiment') == 'ten_seeds':
        from integrate_count_providers_ten_seeds import apply as apply_ten_seeds
        return apply_ten_seeds()
    path = ROOT / policy['comparison']
    assert hashlib.sha256(path.read_bytes()).hexdigest() == policy['sha256']
    campaign = json.loads(path.read_text())
    assert campaign['status'] == 'complete'
    records = {r['dataset']: r for r in campaign['datasets']}
    assert tuple(records) == DATASETS
    baseline_path = ROOT / policy['baseline_audit']
    assert hashlib.sha256(baseline_path.read_bytes()).hexdigest() == policy['baseline_audit_sha256']
    baseline = json.loads(baseline_path.read_text())
    original = {(r['dataset'], r['method']): r for r in baseline['rows']}
    lines = [r'\begin{minipage}{\textwidth}\centering\small\setlength{\tabcolsep}{4pt}',
        r'\captionof{table}{Filtered frequency estimation strategies. Original CC+sampling and Sampling only rows use an 8,192-row/table sampling cap. The additional larger-budget sampler fills at least 99.9\% of CC\textquotesingle s serialized-state size. Timing cohorts and boundaries are distinguished in the text.}\label{tab:filtered-frequency}',
        r'\fitwidth{\textwidth}{\begin{tabular}{lrrrrrrr}\toprule',
        r' & & & & \multicolumn{4}{c}{q-error}\\',
        r'Strategy & Build time (s) & State (MiB) & Mean CE (ms) & Mean & Median & P95 & P99\\\midrule']
    rows = []
    keys = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')
    for i, (dataset, label) in enumerate(zip(DATASETS, LABELS)):
        rec = records[dataset]
        assert rec['same_partitions_verified'] and rec['cc_estimate_parity_verified']
        cc, sampling = (rec['metrics'][m] for m in ('conditional', 'block'))
        assert cc['state_bytes'] == rec['target_bytes']
        assert .999 <= sampling['state_bytes'] / cc['state_bytes'] <= 1
        assert sampling['rows_per_table'] > 8192
        if i:
            lines.append(r'\midrule')
        count = len(rec['rows']['conditional'])
        assert count == len(rec['rows']['block'])
        lines += [r'\multicolumn{8}{l}{\textbf{' + label + f' ({count} queries)' + r'}}\\*', r'\midrule']
        entries = [('conditional', 'CC+sampling', original[dataset, 'conditional']),
                   ('block', 'Sampling only', original[dataset, 'block']),
                   ('block_matched', 'Sampling only (larger budget)', rec['metrics']['block'])]
        for method, name, metrics in entries:
            lines.append(' & '.join([name, *(fmt(metrics[k]) for k in keys)]) + r' \\')
            if method == 'block_matched':
                rows.append(dict(dataset=dataset, method=method, label=name, queries=count,
                    source=str(path.relative_to(ROOT)), source_dataset=dataset,
                    sha256=policy['sha256'], **metrics))
            else:
                rows.append(dict(metrics))
    lines.append(r'\bottomrule\end{tabular}}\end{minipage}')
    (OUT / 'filtered_frequency_tables.tex').write_text('\n'.join(lines) + '\n')
    caps = ', '.join(f"{records[d]['selected_rows_per_table']:,}" for d in DATASETS)
    protocol = (
        r'Table~\ref{tab:filtered-frequency} restores the original CC+sampling and Sampling only rows '
        r'(8,192 sampled rows/table) and adds Sampling only (larger budget). Its row caps are '
        + caps + r' for STATS-CEB, IMDb 1\%, full IMDb and Financial. Byte-only calibration fills '
        r'at least 99.9\% of CC\textquotesingle s state without exceeding it. All share the verified '
        r'partitions, at most 64 blocks/domain, seed 17 and 392 queries.'
        '\n\n'
        r'Original rows retain historical CE and first native build times, excluding later compaction. '
        r'Additional rows use median native construction over three builds including compaction, and '
        r'mean per-query median CE over seven calls after two warmups, interleaved with a fresh CC control. '
        r'Native build time excludes source I/O/encoding, startup, serialization/loading and calibration. '
        r'New estimates are independently verified in NumPy; CC estimates reproduce the originals.'
    )
    section = '% FILTERED_FREQUENCY_START\n' + r'\clearpage' + '\n' + r'\twocolumn[{\input{filtered_frequency_tables.tex}\par\vspace{1em}}]' + '\n'
    section += r'\subsection{Filtered Frequency Estimation Strategies}\label{sec:filtered-frequency}' + '\n'
    section += protocol + '\n\n' + policy['discussion'] + '\n\n'
    manuscript = OUT / 'main.tex'
    text = manuscript.read_text()
    start = text.index('% FILTERED_FREQUENCY_START')
    end = text.index(r'\subsection{Limits and Reproducibility}', start)
    manuscript.write_text(text[:start] + section + text[end:])
    (OUT / 'filtered_frequency_audit.json').write_text(json.dumps(dict(
        comparison=str(path.relative_to(ROOT)), comparison_sha256=policy['sha256'],
        baseline_audit=str(baseline_path.relative_to(ROOT)), baseline_audit_sha256=policy['baseline_audit_sha256'],
        datasets=list(DATASETS), rows=rows, fresh_experiments=True,
        budget_selection='Byte sizes only; sampling <= CC state, >=99.9% filled',
        build_boundary='Original rows: first native build excluding later offline compaction; additional rows: median of three native builds plus compaction; I/O/encoding, startup, serialization/loading and calibration excluded',
        timing_design='Original rows retain historical CE; larger-budget rows: two warmups, seven calls/query, interleaved with fresh CC control; cross-cohort ratios descriptive'), indent=2) + '\n')


if __name__ == '__main__':
    apply()
