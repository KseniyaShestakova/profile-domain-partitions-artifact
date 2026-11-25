"""Split TPC portions out of main-body tables without altering measurements."""
from pathlib import Path
import hashlib
import json
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
BEFORE = OUT / 'before_tpc_appendix_20261125'
REAL = ('stats', 'imdb_1pct', 'imdb_full', 'financial')
TPC = ('tpch_0.01', 'tpch_0.1', 'tpcds')
LABELS = dict(zip(REAL + TPC, ('STATS-CEB', r'IMDb 1\%', 'Full IMDb', 'Financial', 'TPC-H .01', 'TPC-H .1', 'TPC-DS 1')))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table_block(text, label):
    anchor = text.index(r'\label{' + label + '}')
    start = text.rfind(r'\begin{table*}', 0, anchor)
    end = text.index(r'\end{table*}', anchor) + len(r'\end{table*}')
    return text[start:end]


def split_rows(block, start_marker, end_marker):
    body = block.split(start_marker)[1].split(end_marker)[0]
    rows = [line for line in body.splitlines() if ' & ' in line]
    selected = lambda ids: '\n' + '\n'.join(line for line in rows if any(line.startswith(LABELS[ds] + ' & ') for ds in ids)) + '\n'
    return [block.replace(start_marker + body + end_marker, start_marker + selected(ids) + end_marker) for ids in (REAL, TPC)]


def prep_slice(text, ids, label, caption):
    lines = [r'\begin{table*}[t]\centering\small\setlength{\tabcolsep}{3pt}',
        r'\caption{' + caption + r'}\label{' + label + '}',
        r'\fitwidth{\textwidth}{\begin{tabular}{l' + 'r' * (2 * len(ids)) + r'}\toprule',
        'Method & ' + ' & '.join(r'\multicolumn{2}{c}{' + LABELS[ds] + '}' for ds in ids) + r' \\',
        ' & ' + ' & '.join(['Prep. & MiB'] * len(ids)) + r' \\\midrule']
    for line in text.splitlines():
        cells = line.removesuffix(r' \\').split(' & ')
        if len(cells) != 15 or cells[0] in ('Method', ''):
            continue
        values = [value for ds in ids for value in cells[1 + 2 * (REAL + TPC).index(ds):3 + 2 * (REAL + TPC).index(ds)]]
        lines.append(' & '.join([cells[0], *values]) + r' \\')
    lines.append(r'\bottomrule\end{tabular}}\end{table*}')
    return '\n'.join(lines) + '\n'


def accuracy_groups(text):
    groups = {}
    for ds in REAL + TPC:
        marker = r'\label{tab:accuracy-' + ds + '}'
        tail = text.split(marker, 1)[1]
        data = []
        for line in tail.splitlines():
            if line.startswith((r'\midrule', r'\bottomrule')):
                break
            if ' & ' in line:
                data.append(line)
        groups[ds] = data
    return groups


def accuracy_table(groups, columns, label, caption):
    lines = [r'\begin{table*}[t]\centering\small\setlength{\tabcolsep}{2pt}',
        r'\caption{' + caption + r'}\label{' + label + '}']
    for ci, datasets in enumerate(columns):
        if ci:
            lines.append(r'\hfill')
        lines += [r'\begin{minipage}[t]{0.49\textwidth}\centering',
            r'\fitwidth{\linewidth}{\begin{tabular}[t]{lrrrrr}\toprule',
            r' & \multicolumn{2}{c}{CE (ms)} & \multicolumn{3}{c}{q-error}\\',
            r'Method & Mean & Median & P50 & P95 & P99\\\midrule']
        for di, ds in enumerate(datasets):
            if di:
                lines.append(r'\midrule')
            lines += [r'\multicolumn{6}{l}{\textbf{' + LABELS[ds] + r'}}\\*',
                r'\midrule', r'\label{tab:accuracy-' + ds + '}', *groups[ds]]
        lines.append(r'\bottomrule\end{tabular}}\end{minipage}%')
    lines.append(r'\end{table*}')
    return '\n'.join(lines) + '\n'


def apply():
    main = (OUT / 'main.tex').read_text()
    if '% TPC_APPENDIX_TABLES_START' in main:
        return
    BEFORE.mkdir(exist_ok=True)
    names = ('main.tex', 'prep_tables.tex', 'accuracy_tables.tex', 'e2e_tables.tex',
        'cc_partition_accuracy_tables.tex', 'cc_partition_cost_tables.tex', 'references.bib')
    for name in names:
        if not (BEFORE / name).exists():
            shutil.copy2(OUT / name, BEFORE / name)
    pdf = ROOT / 'output/pdf/profile_partitions_clean.pdf'
    backup = ROOT / 'output/pdf/profile_partitions_clean.before_tpc_appendix_20261125.pdf'
    if not backup.exists():
        shutil.copy2(pdf, backup)
    data = table_block(main, 'tab:data')
    data_real, data_tpc = split_rows(data, '% DATASET_ROWS_START', '% DATASET_ROWS_END')
    data_real = data_real.replace('Retained database projections.',
        r'Retained real-data projections. TPC projections are in Table~\ref{tab:tpc-data} in Appendix~\ref{app:tpc-results}.')
    data_tpc = data_tpc.replace(r'\label{tab:data}', r'\label{tab:tpc-data}').replace('Retained database projections.', 'Retained TPC database projections.')
    main = main.replace(data, data_real)
    ablation = table_block(main, 'tab:ablation')
    ab_real, ab_tpc = split_rows(ablation, '% ABLATION_ROWS_START', '% ABLATION_ROWS_END')
    ab_real = ab_real.replace('Native partition-plus-sampling ablation:',
        r'Real-data partition-plus-sampling ablation (TPC results: Table~\ref{tab:tpc-ablation}, Appendix~\ref{app:tpc-results}):')
    ab_tpc = ab_tpc.replace(r'\label{tab:ablation}', r'\label{tab:tpc-ablation}').replace('Native partition-plus-sampling ablation:', 'TPC partition-plus-sampling ablation:')
    main = main.replace(ablation, ab_real)
    prep = (OUT / 'prep_tables.tex').read_text()
    shared = ('Preprocessing (s) and compact serialized inference state (MiB). --: unknown/unavailable; n/e: no selected experiment. '
        'Native PostgreSQL catalog storage is unavailable; preprocessing reports ANALYZE. Original configurations and timing cohorts are retained.')
    (OUT / 'prep_tables.tex').write_text(prep_slice(prep, REAL, 'tab:prep',
        shared + r' Real-data configurations; TPC configurations appear in Table~\ref{tab:tpc-prep} in Appendix~\ref{app:tpc-results}.'))
    tpc_prep = prep_slice(prep, TPC, 'tab:tpc-prep', shared + ' TPC configurations. TKHist TPC-DS state supports 104/120 queries.')
    groups = accuracy_groups((OUT / 'accuracy_tables.tex').read_text())
    shared = ('Full-query estimation latency (ms) and P50/P95/P99 q-error. Quantiles use successful queries; '
        r'CE/E2E coverage is reported in Table~\ref{tab:e2e}. PostgreSQL uses freshly built native statistics.')
    (OUT / 'accuracy_tables.tex').write_text(accuracy_table(groups, (REAL[:2], REAL[2:]), 'tab:accuracy',
        shared + r' Real-data configurations; TPC configurations appear in Table~\ref{tab:tpc-accuracy} in Appendix~\ref{app:tpc-results}.'))
    tpc_accuracy = accuracy_table(groups, (TPC[:2], TPC[2:]), 'tab:tpc-accuracy',
        shared + ' TPC configurations. TKHist TPC-DS quantiles use its 104/120 successful queries; other methods can have different successful subsets.')
    main = main.replace('Table~\\ref{tab:data} summarizes the seven configurations.',
        r'Table~\ref{tab:data} summarizes the four real-data configurations. The three TPC configurations are reported in Table~\ref{tab:tpc-data} in Appendix~\ref{app:tpc-results}.')
    main = main.replace('Table~\\ref{tab:prep} separates native construction time from serialized inference state.',
        r'Table~\ref{tab:prep} separates native construction time from serialized inference state on real data; Table~\ref{tab:tpc-prep} gives the TPC results.')
    main = main.replace('Table~\\ref{tab:accuracy} reports the included methods in dataset row groups.',
        r'Table~\ref{tab:accuracy} reports the included methods on real data; Table~\ref{tab:tpc-accuracy} gives the corresponding TPC results.')
    main = main.replace('On TPC-DS, it completes 104/120 CE and E2E queries.',
        r'On TPC-DS (Table~\ref{tab:tpc-accuracy}), it completes 104/120 CE and E2E queries.')
    main = main.replace(r'\appendix', r'\clearpage' + '\n' + r'\appendix', 1)
    insertion = ('% TPC_APPENDIX_TABLES_START\n' + r'\onecolumn' + '\n'
        + r'\section{TPC Workload Results}\label{app:tpc-results}' + '\n'
        + r'Tables~\ref{tab:tpc-data}--\ref{tab:tpc-ablation} contain the TPC-H SF 0.01, TPC-H SF 0.1, and TPC-DS SF 1 portions of the main comparison. '
        + 'All measurements, successful-query subsets and configurations are unchanged. '
        + r'The shared-engine timing and detailed CC-strategy tables below continue to include all seven datasets.' + '\n'
        + r'\input{tpc_tables.tex}' + '\n' + r'\twocolumn' + '\n% TPC_APPENDIX_TABLES_END\n\n')
    main = main.replace(r'\section{Detailed Shared-Engine Timings}', insertion + r'\section{Detailed Shared-Engine Timings}', 1)
    (OUT / 'main.tex').write_text(main)
    appendix_tables = '\n\n'.join((data_tpc, tpc_prep, tpc_accuracy, ab_tpc)) + '\n'
    (OUT / 'tpc_tables.tex').write_text(appendix_tables.replace(r'\begin{table*}[t]', r'\begin{table*}[!htbp]'))
    audit = dict(status='source_relocated', real_datasets=list(REAL), appendix_datasets=list(TPC),
        before_sources={name: sha(BEFORE / name) for name in names},
        appendix_tables=['tab:tpc-data', 'tab:tpc-prep', 'tab:tpc-accuracy', 'tab:tpc-ablation'],
        no_measurements_changed=True, no_benchmarks_run=True)
    (OUT / 'tpc_appendix_policy.json').write_text(json.dumps(audit, indent=2) + '\n')
    print('Moved TPC portions of four main-body tables to the appendix.')
    if (OUT/'cc_tables_main_policy.json').exists():
        from move_cc_partition_tables_to_main import apply as move_cc
        move_cc()


if __name__ == '__main__':
    apply()
