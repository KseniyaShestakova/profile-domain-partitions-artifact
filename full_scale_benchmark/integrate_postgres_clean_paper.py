"""Add audited native PostgreSQL to the clean paper without changing old cells.

Run after add_p99_clean_paper.py. The first integration freezes the pre-PostgreSQL
sources; reruns use those same sources so estimator rows cannot be duplicated.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import statistics

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
BEFORE = OUT / 'before_postgres_20261125'
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds')
LABELS = dict(zip(DATASETS, ('STATS-CEB', r'IMDb 1\%', 'Full IMDb', 'Financial', 'TPC-H .01', 'TPC-H .1', 'TPC-DS 1')))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def quantile(values, p):
    if not values:
        return None
    values = sorted(values)
    location = (len(values) - 1) * p
    i = int(location)
    return values[i] + (values[min(i + 1, len(values) - 1)] - values[i]) * (location - i)


def fmt(value):
    if value is None:
        return '--'
    if abs(value) >= 10000:
        return f'{value:.0f}'
    return f'{value:.3f}' if abs(value) < 10 else f'{value:.2f}'


def phases(record):
    values = [[], [], []]
    per_query = {}
    for row in record['rows']:
        runs = row.get('end_to_end', [])
        repeats = record['configuration'].get('execution_repeats', 1)
        if len(runs) != repeats or any(e['status'] != 'ok' for e in runs):
            continue
        for j, key in enumerate(('planning_and_estimation_seconds', 'execution_seconds', 'total_seconds')):
            values[j].append(statistics.median(e[key] * 1000 for e in runs))
        per_query[row['index']] = statistics.median(e['total_seconds'] for e in runs)
    return values, per_query


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, required=True)
    args = parser.parse_args()
    results = args.results.resolve()
    validation = json.loads((results / 'validation.json').read_text())
    assert validation['status'] == 'passed'
    BEFORE.mkdir(exist_ok=True)
    names = ('main.tex', 'accuracy_tables.tex', 'e2e_tables.tex', 'prep_tables.tex', 'references.bib')
    for name in names:
        if not (BEFORE / name).exists():
            assert 'PostgreSQL' not in (OUT / name).read_text() or name in ('main.tex', 'references.bib')
            shutil.copy2(OUT / name, BEFORE / name)
    pdf = ROOT / 'output/pdf/profile_partitions_clean.pdf'
    backup = ROOT / 'output/pdf/profile_partitions_clean.before_postgres_20261125.pdf'
    if not backup.exists():
        shutil.copy2(pdf, backup)
    source_selection = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    summary = {}
    sources = {}
    for dataset in DATASETS:
        path = results / dataset / 'postgres/result.json'
        check = next(v for v in validation['datasets'] if v['dataset'] == dataset)
        assert sha(path) == check['sha256']
        record = json.loads(path.read_text())
        cc_path = Path(source_selection[dataset]['sources']['conditional']['source'])
        if not cc_path.is_absolute():
            cc_path = ROOT / cc_path
        assert sha(cc_path) == source_selection[dataset]['sources']['conditional']['sha256']
        cc = json.loads(cc_path.read_text())
        identity = lambda d: [(r['index'], r['sql'], r['truth']) for r in d['rows']]
        assert identity(record) == identity(cc)
        for source in (path, cc_path):
            sources[str(source.relative_to(ROOT))] = sha(source)
        good = [r for r in record['rows'] if r['estimate'] is not None]
        qs = [r['qerror'] for r in good]
        times = [r['estimation_seconds'] * 1000 for r in good]
        phase, a = phases(record)
        _, b = phases(cc)
        common = sorted(set(a) & set(b))
        ratios = [a[i] / b[i] for i in common]
        summary[dataset] = dict(total=record['total_query_count'], ce=len(good), e2e=len(a), pairs=len(common),
            accuracy=[statistics.mean(times), statistics.median(times), *[quantile(qs, p) for p in (.5, .95, .99)]],
            qerrors=qs, ce_ms=times, phase_ms=phase,
            absolute=[x for values in phase for x in (statistics.mean(values) if values else None, *[quantile(values, p) for p in (.5, .95, .99)])],
            ratios=ratios, ratio_indices=common,
            ratio_statistics=[math.exp(statistics.mean(math.log(v) for v in ratios)) if ratios else None,
                *[quantile(ratios, p) for p in (.5, .95, .99)]],
            preprocessing_seconds=record['metrics']['preprocessing_seconds'])

    prep = (BEFORE / 'prep_tables.tex').read_text()
    match = re.search(r'^DuckDB & .+?\\\\$', prep, re.M)
    assert match
    cells = [v for ds in DATASETS for v in (fmt(summary[ds]['preprocessing_seconds']), '--')]
    prep = prep.replace(match.group(), match.group() + '\n' + ' & '.join(['PostgreSQL', *cells]) + r' \\')
    prep = prep.replace('Original baseline configurations are retained.',
        'Original baseline configurations are retained. PostgreSQL reports ANALYZE time; isolated native catalog storage is unavailable.')
    (OUT / 'prep_tables.tex').write_text(prep)

    text = (BEFORE / 'accuracy_tables.tex').read_text()
    dataset = None
    new = []
    for line in text.splitlines():
        if line.startswith(r'\label{tab:accuracy-'):
            dataset = line.split('accuracy-')[1].split('}')[0]
        new.append(line)
        if line.startswith('DuckDB & '):
            new.append(' & '.join(['PostgreSQL', *map(fmt, summary[dataset]['accuracy'])]) + r' \\')
    text = '\n'.join(new) + '\n'
    # The extra comparator adds one row per dataset; keep the tallest panel
    # above the footer while preserving the existing font size and numeric cells.
    text = text.replace(r'\arraystretch}{0.95}', r'\arraystretch}{0.90}')
    text = text.replace(r'\centering\small', r'\centering\footnotesize')
    text = text.replace('Each panel repeats the same columns.',
        'Each panel repeats the same columns. PostgreSQL uses freshly built native statistics; coverage is given in Table~\\ref{tab:e2e}.')
    (OUT / 'accuracy_tables.tex').write_text(text)

    text = (BEFORE / 'e2e_tables.tex').read_text()
    dataset = None
    new = []
    for line in text.splitlines():
        if line.startswith(r'\label{tab:e2e-'):
            dataset = line.split('e2e-')[1].split('}')[0]
        new.append(line)
        if not line.startswith('DuckDB & '):
            continue
        count = len(line.removesuffix(r' \\').split(' & '))
        s = summary[dataset]
        if count == 13:
            values = list(map(fmt, s['absolute']))
        elif count == 6:
            values = [*map(fmt, s['ratio_statistics']), f"{s['e2e']}/{s['pairs']}"]
        else:
            raise AssertionError(('Unexpected timing row', line))
        new.append(' & '.join(['PostgreSQL', *values]) + r' \\')
    text = '\n'.join(new) + '\n'
    text = text.replace(r'\begin{table*}[p]', r'\begin{table*}[p]\renewcommand{\arraystretch}{0.90}')
    text = text.replace('cross-cohort ratios are descriptive.',
        'PostgreSQL uses native CE with the same shared executor; cross-cohort ratios are descriptive.')
    (OUT / 'e2e_tables.tex').write_text(text)

    main = (BEFORE / 'main.tex').read_text()
    start = main.index(r'\begin{table*}[t]\centering\footnotesize', main.index(r'\subsection{Partition Ablation'))
    end = main.index(r'\end{table*}', start) + len(r'\end{table*}')
    block = main[start:end]
    block = block.replace(r'\begin{tabular}{l' + 18 * 'r' + '}', r'\begin{tabular}{l' + 21 * 'r' + '}')
    block = block.replace(r'\multicolumn{3}{c}{Serial V-optimal (F,F), CC}\\',
        r'\multicolumn{3}{c}{Serial V-optimal (F,F), CC} & \multicolumn{3}{c}{PostgreSQL (external)}\\')
    block = block.replace(r'P50 & P95 & P99\\\midrule', r'P50 & P95 & P99 & P50 & P95 & P99\\\midrule')
    for ds in DATASETS:
        match = re.search('^' + re.escape(LABELS[ds]) + r' & .+?\\\\$', block, re.M)
        assert match
        values = summary[ds]['accuracy'][2:]
        block = block.replace(match.group(), match.group().removesuffix(r' \\') + ' & ' + ' & '.join(map(fmt, values)) + r' \\')
    block = block.replace('All use $K\\le64$', 'Native configurations use $K\\le64$')
    block = block.replace('Actual sampled rows can change with partitions.',
        'Actual sampled rows can change with partitions. PostgreSQL is an external full-pipeline reference, with default statistics target 100, and is not a partition ablation.')
    main = main[:start] + block + main[end:]
    versions = {item['postgres_version'].split(' on ')[0] for item in validation['datasets']}
    assert len(versions) == 1
    version = next(iter(versions))
    description = (r'\paragraph{Standalone PostgreSQL} ' + version + r' supplies native planner cardinalities~\cite{postgresce}. '
        'Each dataset is freshly loaded into an isolated schema using the same encoded values and NULLs. '
        'Integral columns use BIGINT and other numeric columns use DOUBLE PRECISION, matching the native input type policy. '
        'The default statistics target is fixed at 100, with no extended statistics, indexes, or declared key constraints. '
        'Per-table ANALYZE builds native histograms, most-common-value lists and distinct-count estimates; no training queries or answer labels enter statistics construction. '
        'Automatic maintenance is disabled on benchmark tables before loading; explicit ANALYZE fixes the statistics, which are verified unchanged after CE and E2E. '
        'Parallel query and JIT are disabled. Integer-valued predicate constants are serialized as integer literals, avoiding implicit BIGINT-to-NUMERIC casts that bypass column statistics; fractional constants are unchanged. '
        'Each CE call submits this semantically equivalent COUNT SQL to EXPLAIN (FORMAT JSON) and reads the input cardinality below the final aggregate, '
        'rather than its one-row output. Online timings include SQL serialization, server planning, local connection transport and JSON decoding; no answers are cached. '
        'Preprocessing reports ANALYZE separately from source loading; shared catalog storage is unavailable, not zero. '
        'One untimed CE warmup precedes three timed calls. Three shared-engine E2E repetitions use the same 60-second execution cap and exact-count/order checks as the other new baselines. '
        'PostgreSQL supplies every connected-subplan estimate to the common left-deep optimizer; execution remains in DuckDB, so these are not native PostgreSQL execution timings. '
        'The campaign uses the exclusive machine lock and forms a new timing cohort on 25 November 2026.\n\n')
    main = main.replace(r'\paragraph{TKHist.}', description + r'\paragraph{TKHist.}')
    main = main.replace("DuckDB's native EXPLAIN estimates~\\cite{duckdb},", "DuckDB's native EXPLAIN estimates~\\cite{duckdb}, standalone PostgreSQL's native statistics~\\cite{postgresce},")
    main = main.replace('All three of our variants are included;', 'Standalone PostgreSQL uses data-only native statistics. All three of our variants are included;')
    coverage = '; '.join(f"{LABELS[ds]} {summary[ds]['ce']}/{summary[ds]['total']} CE and {summary[ds]['e2e']}/{summary[ds]['total']} E2E" for ds in DATASETS)
    results_prose = ('Standalone PostgreSQL completes ' + str(validation['successful_ce']) + '/618 full-query CE cases and '
        + str(validation['successful_e2e']) + '/618 shared-engine E2E cases. Coverage by dataset is ' + coverage + '. '
        'For full IMDb its P50/P95/P99 q-errors are ' + '/'.join(map(fmt, summary['imdb_full']['accuracy'][2:]))
        + '. Table~\\ref{tab:ablation} repeats PostgreSQL only as an external reference. '
        'All PostgreSQL/CC E2E ratios pair identical successful SQL/truth instances with the exact historical CC cohort; '
        'they are descriptive comparisons across measurement cohorts.\n\n')
    main = main.replace(r'\subsection{Partition Ablation and Filter Sensitivity}', results_prose + r'\subsection{Partition Ablation and Filter Sensitivity}')
    (OUT / 'main.tex').write_text(main)
    bib = (BEFORE / 'references.bib').read_text()
    bib += '\n' + r'@misc{postgresce, author={{PostgreSQL Global Development Group}}, title={{PostgreSQL} 16 Documentation: Row Estimation Examples}, url={https://www.postgresql.org/docs/16/row-estimation-examples.html}, year={2026}}' + '\n'
    (OUT / 'references.bib').write_text(bib)
    audit = dict(status='generated', results=str(results.relative_to(ROOT)), validation_sha256=sha(results / 'validation.json'),
        sources=sources, datasets=summary, before_sha256={name: sha(BEFORE / name) for name in names},
        preserved_supplemental_inputs={name: sha(OUT / name) for name in
            ('cc_partition_accuracy_tables.tex', 'cc_partition_cost_tables.tex') if (OUT / name).exists()},
        preserved_original_pdf_sha256=sha(backup), quantile_method='linear interpolation at (n-1)*p',
        added_rows=dict(preprocessing=1, accuracy=7, timing=7, paired_ratios=7), external_ablation_reference_columns=3)
    (OUT / 'postgres_integration_audit.json').write_text(json.dumps(audit, indent=2) + '\n')
    print('Integrated PostgreSQL into preprocessing, accuracy, partition reference and E2E tables.')
    if (OUT / 'partition_display_policy.json').exists():
        from apply_partition_table_display import apply
        apply()


if __name__ == '__main__':
    main()
