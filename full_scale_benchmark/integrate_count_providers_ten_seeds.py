"""Write Table 6 as arithmetic means of ten seed-specific statistics."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial')
LABELS = ('STATS-CEB', r'IMDb 1\%', 'Full IMDb', 'Financial')
METHODS = (('conditional', 'CC+sampling'), ('block', 'Sampling only'),
           ('block_matched', 'Sampling only (larger budget)'))
KEYS = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')


def fmt(v):
    return f'{v:.3f}' if abs(v) < 10000 else f'{v:.0f}'


def apply():
    policy = json.loads((OUT / 'filtered_frequency_policy.json').read_text())
    assert policy['experiment'] == 'ten_seeds'
    path = ROOT / policy['comparison']
    assert hashlib.sha256(path.read_bytes()).hexdigest() == policy['sha256']
    result = json.loads(path.read_text())
    assert result['status'] == 'complete'
    assert len(result['protocol']['seeds']) == len(set(result['protocol']['seeds'])) == 10
    records = {r['dataset']: r for r in result['datasets']}
    assert tuple(records) == DATASETS
    lines = [r'\begin{minipage}{\textwidth}\centering\small\setlength{\tabcolsep}{4pt}',
        r'\captionof{table}{Filtered frequency estimation strategies, averaged over 10 runs with different sampling seeds for each approach--dataset configuration. Every column is the arithmetic mean of its per-run statistic; median/P95/P99 q-error are averaged run quantiles. The larger sampler matches CC\textquotesingle s serialized-state budget in each run.}\label{tab:filtered-frequency}',
        r'\fitwidth{\textwidth}{\begin{tabular}{lrrrrrrr}\toprule',
        r' & & & & \multicolumn{4}{c}{q-error}\\',
        r'Strategy & Build time (s) & State (MiB) & Mean CE (ms) & Mean & Median & P95 & P99\\\midrule']
    audit_rows = []
    for i, (dataset, label) in enumerate(zip(DATASETS, LABELS)):
        record = records[dataset]
        assert len(record['seeds']) == 10
        if i:
            lines.append(r'\midrule')
        first = json.loads(Path(record['runs'][0]['path']).read_text())
        count = len(first['rows']['conditional'])
        lines += [r'\multicolumn{8}{l}{\textbf{' + label + f' ({count} queries per run)' + r'}}\\*', r'\midrule']
        for method, name in METHODS:
            values = record['means'][method]
            cells = [fmt(values[k]) for k in KEYS]
            if dataset == 'financial' and method == 'block_matched' and policy.get('build_outlier'):
                cells[0] += r'$^{\dagger}$'
            lines.append(' & '.join([name, *cells]) + r' \\')
            audit_rows.append(dict(dataset=dataset, method=method, label=name, queries_per_run=count,
                runs=10, source=policy['comparison'], sha256=policy['sha256'], **values))
    lines.append(r'\bottomrule\end{tabular}}')
    if policy.get('build_note'):
        lines.append(r'\par\smallskip\noindent\footnotesize ' + policy['build_note'])
    lines.append(r'\end{minipage}')
    (OUT / 'filtered_frequency_tables.tex').write_text('\n'.join(lines) + '\n')
    protocol = (
        r'Table~\ref{tab:filtered-frequency} averages 10 runs with distinct sampling seeds for each of '
        r'12 configurations: 120 measured synopses and 11,760 full-query estimates. Seeds are paired across '
        r'strategies. CC and the original sampler use at most 8,192 rows/table; the larger sampler fills '
        r'at least 99.9\% of each seed\textquotesingle s CC state without exceeding it, using byte-only '
        r'calibration. All share verified degree-preserving partitions and at most 64 blocks/domain.'
        '\n\n'
        r'Each column averages ten per-run statistics; q-error quantiles are computed within each run '
        r'before averaging. Per-run mean CE averages query medians of seven calls after two warmups. '
        r'Build time includes native construction and compaction, excluding source I/O/encoding, startup, '
        r'serialization/loading and calibration. Method order rotates; all three states are resident for CE. '
        r'All estimates are independently verified in NumPy.'
    )
    if policy.get('build_replacement'):
        protocol += (' ' + r'One interrupted Financial build was repeated with identical state; its rebuild time is used.')
    section = '% FILTERED_FREQUENCY_START\n' + r'\clearpage' + '\n'
    section += r'\twocolumn[{\input{filtered_frequency_tables.tex}\par\vspace{1em}}]' + '\n'
    section += r'\subsection{Filtered Frequency Estimation Strategies}\label{sec:filtered-frequency}' + '\n'
    section += protocol + '\n\n' + policy['discussion'] + '\n\n'
    p = OUT / 'main.tex'
    text = p.read_text()
    a = text.index('% FILTERED_FREQUENCY_START')
    b = text.index(r'\subsection{Limits and Reproducibility}', a)
    p.write_text(text[:a] + section + text[b:])
    (OUT / 'filtered_frequency_audit.json').write_text(json.dumps(dict(
        experiment='ten_seeds', comparison=policy['comparison'], comparison_sha256=policy['sha256'],
        datasets=list(DATASETS), seeds=result['protocol']['seeds'], rows=audit_rows,
        runs_per_configuration=10, aggregation=result['protocol']['aggregation'],
        protocol=result['protocol']), indent=2) + '\n')


if __name__ == '__main__':
    apply()
