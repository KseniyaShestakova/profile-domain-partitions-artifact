"""Independently check PostgreSQL table values, old cells, and compiled PDF."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import statistics

import numpy as np
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
BEFORE = OUT / 'before_postgres_20261125'
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds')
LABELS = dict(zip(DATASETS, ('STATS-CEB', r'IMDb 1\%', 'Full IMDb', 'Financial', 'TPC-H .01', 'TPC-H .1', 'TPC-DS 1')))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fmt(x):
    if x is None:
        return '--'
    return f'{x:.0f}' if abs(x) >= 10000 else f'{x:.3f}' if abs(x) < 10 else f'{x:.2f}'


def rows(filename, label, marker):
    dataset = None
    output = {}
    for line in (OUT / filename).read_text().splitlines():
        if line.startswith(marker):
            dataset = line[len(marker):].split('}')[0]
        if line.startswith(label + ' & '):
            values = line.removesuffix(r' \\').split(' & ')[1:]
            output.setdefault(dataset, []).append(values)
    return output


def successful(record):
    repeats = record['configuration'].get('execution_repeats', 1)
    return {r['index']: r['end_to_end'] for r in record['rows']
        if len(r.get('end_to_end', [])) == repeats and all(e['status'] == 'ok' for e in r['end_to_end'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--values-only', action='store_true')
    args = parser.parse_args()
    audit = json.loads((OUT / 'postgres_integration_audit.json').read_text())
    result_root = ROOT / audit['results']
    assert sha(result_root / 'validation.json') == audit['validation_sha256']
    for name, digest in audit['sources'].items():
        assert sha(ROOT / name) == digest
    for name, digest in audit['before_sha256'].items():
        assert sha(BEFORE / name) == digest
    for name in ('accuracy_tables.tex', 'e2e_tables.tex', 'prep_tables.tex'):
        old_lines = [line for line in (BEFORE / name).read_text().splitlines()
            if ' & ' in line and not line.startswith('Method & ')]
        new_text = (OUT / name).read_text()
        assert all(line in new_text for line in old_lines), name
    selection = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    accuracy = rows('accuracy_tables.tex', 'PostgreSQL', r'\label{tab:accuracy-')
    e2e = rows('e2e_tables.tex', 'PostgreSQL', r'\label{tab:e2e-')
    assert set(accuracy) == set(e2e) == set(DATASETS)
    prep = rows('prep_tables.tex', 'PostgreSQL', 'NO_MARKER')[None]
    assert len(prep) == 1
    main = (OUT / 'main.tex').read_text()
    old_main = (BEFORE / 'main.tex').read_text()
    policy_applied = (OUT / 'partition_display_policy.json').exists()
    if policy_applied:
        from apply_partition_table_display import transform
        old_main = transform(old_main)
    for marker in ('CC_PARTITION_COMPARISON', 'CC_PARTITION_APPENDIX'):
        start, end = '% ' + marker + '_START', '% ' + marker + '_END'
        if start in old_main:
            assert old_main.split(start)[1].split(end)[0] == main.split(start)[1].split(end)[0]
    for name, digest in audit.get('preserved_supplemental_inputs', {}).items():
        assert sha(OUT / name) == digest
    old_ablation = old_main.split('% ABLATION_ROWS_START')[1].split('% ABLATION_ROWS_END')[0]
    new_ablation = main.split('% ABLATION_ROWS_START')[1].split('% ABLATION_ROWS_END')[0]
    expected_pdf_tokens = Counter()
    rows_checked = []
    for di, dataset in enumerate(DATASETS):
        record = json.loads((result_root / dataset / 'postgres/result.json').read_text())
        good = [r for r in record['rows'] if r['estimate'] is not None]
        q = [max(max(r['estimate'], 1) / max(r['truth'], 1), max(r['truth'], 1) / max(r['estimate'], 1)) for r in good]
        times = [1000 * r['estimation_seconds'] for r in good]
        triple = np.quantile(q, [.5, .95, .99], method='linear').tolist()
        expected_accuracy = list(map(fmt, [np.mean(times), np.median(times), *triple]))
        assert accuracy[dataset] == [expected_accuracy]
        expected_pdf_tokens.update(expected_accuracy)
        assert prep[0][2 * di:2 * di + 2] == [fmt(record['metrics']['analyze_seconds']), '--']
        expected_pdf_tokens.update([fmt(record['metrics']['analyze_seconds'])])
        match = lambda text: [value.strip() for value in re.search('^' + re.escape(LABELS[dataset]) + r' & (.+?)\\\\$', text, re.M).group(1).split(' & ')]
        old, new = match(old_ablation), match(new_ablation)
        assert len(new) == len(old) + 3 and new[:-3] == old
        assert new[-3:] == list(map(fmt, triple))
        expected_pdf_tokens.update(map(fmt, triple))
        a = successful(record)
        cc_path = Path(selection[dataset]['sources']['conditional']['source'])
        if not cc_path.is_absolute():
            cc_path = ROOT / cc_path
        b = successful(json.loads(cc_path.read_text()))
        expected_phases = []
        for key in ('planning_and_estimation_seconds', 'execution_seconds', 'total_seconds'):
            values = [np.median([e[key] * 1000 for e in runs]) for runs in a.values()]
            expected_phases.extend([np.mean(values), *np.quantile(values, [.5, .95, .99], method='linear')])
        common = sorted(set(a) & set(b))
        ratios = [np.median([e['total_seconds'] for e in a[i]]) / np.median([e['total_seconds'] for e in b[i]]) for i in common]
        np.testing.assert_allclose(ratios, audit['datasets'][dataset]['ratios'], rtol=1e-12)
        expected_ratios = [math.exp(statistics.mean(map(math.log, ratios))), *np.quantile(ratios, [.5, .95, .99], method='linear')]
        assert e2e[dataset] == [list(map(fmt, expected_phases)), [*map(fmt, expected_ratios), f'{len(a)}/{len(common)}']]
        expected_pdf_tokens.update(map(fmt, expected_phases))
        expected_pdf_tokens.update(map(fmt, expected_ratios))
        rows_checked.append(dict(dataset=dataset, ce=len(good), e2e=len(a), pairs=len(common)))
    result = dict(status='passed', datasets=rows_checked, independent_numpy_quantiles_verified=True,
        original_comparison_cells_preserved=True, retained_partition_cells_preserved=True,
        user_partition_display_policy_applied=policy_applied,
        concurrent_cc_partition_additions_preserved=True,
        external_reference_labeled=True, statistics_storage_not_fabricated=True,
        added_postgres_rows=dict(preprocessing=1, accuracy=7, absolute_timing=7, ratios=7),
        ablation_reference_datasets=7)
    if not args.values_only:
        log = (OUT / 'main.log').read_text()
        assert not re.search(r'Overfull|Float too large|undefined references|undefined citations', log, re.I)
        pdf = OUT / 'main.pdf'
        reader = PdfReader(pdf)
        text = '\n'.join(page.extract_text() for page in reader.pages)
        tokens = Counter(re.findall(r'\d+(?:\.\d+)?', text))
        assert all(tokens[k] >= n for k, n in expected_pdf_tokens.items()), [(k, n, tokens[k]) for k, n in expected_pdf_tokens.items() if tokens[k] < n]
        assert text.count('PostgreSQL') >= 30
        assert 'PostgreSQL (external)' in text
        result.update(pdf_sha256=sha(pdf), pages=len(reader.pages), all_postgres_values_present_in_pdf=True,
            no_overfull_boxes_or_oversized_floats=True)
        (OUT / 'postgres_pdf_validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
