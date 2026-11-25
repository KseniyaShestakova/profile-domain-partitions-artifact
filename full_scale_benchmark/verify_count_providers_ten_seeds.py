"""Verify all ten-run Table 6 statistics against seed/query-level evidence."""
from pathlib import Path
import hashlib
import json
import math
import re
import statistics
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'
METHODS = ('conditional', 'block', 'block_matched')
KEYS = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def close(a, b):
    assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-7), (a, b)


def main():
    policy = json.loads((OUT / 'filtered_frequency_policy.json').read_text())
    assert policy['experiment'] == 'ten_seeds'
    source = ROOT / policy['comparison']
    assert sha(source) == policy['sha256']
    campaign = json.loads(source.read_text())
    protocol = campaign['protocol']
    assert campaign['status'] == 'complete' and len(campaign['runs']) == 40
    seeds = protocol['seeds']
    assert len(seeds) == len(set(seeds)) == 10
    for name, digest in protocol['implementation_hashes'].items():
        assert sha(ROOT / name) == digest
    selection_path = ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json'
    assert sha(selection_path) == protocol['selection_sha256']
    selection = json.loads(selection_path.read_text())
    overrides = {(o['dataset'], o['seed'], o['method']): o for o in campaign.get('build_time_overrides', [])}
    if overrides:
        raw = campaign['raw_comparison']
        assert sha(ROOT / raw['path']) == raw['sha256']
        assert len(overrides) == 1
    checked, checked_configs, max_slack = 0, 0, 0
    computed = {}
    identities = {}
    sample_caps = {}
    for entry in campaign['runs']:
        path = Path(entry['path'])
        assert sha(path) == entry['sha256']
        run = json.loads(path.read_text())
        ds, seed = run['dataset'], run['seed']
        assert ds == entry['dataset'] and seed == entry['seed']
        assert run['status'] == 'complete' and run['same_partitions_verified']
        assert run['implementation_hashes'] == protocol['implementation_hashes']
        assert .999 <= run['allocation']['fill'] <= 1
        max_slack = max(max_slack, 1 - run['allocation']['fill'])
        sample_caps.setdefault(ds, []).append(run['allocation']['selected_rows'])
        for method in METHODS:
            assert (ds, seed, method) not in computed
            rows = run['rows'][method]
            ids = [(r['index'], r['sql'], r['truth']) for r in rows]
            if ds not in identities:
                meta = selection[ds]['sources']['conditional']
                selected_path = Path(meta['source'])
                assert sha(selected_path) == meta['sha256']
                selected_rows = json.loads(selected_path.read_text())['rows']
                identities[ds] = [(r['index'], r['sql'], r['truth']) for r in selected_rows]
                fixture = Path(run['source_fixture'])
                reference = json.loads((fixture.parent / 'degree_preserved/result.json').read_text())
                assert sha(fixture) == reference['source_sha256']
            assert identities[ds] == ids
            errors, ce_times = [], []
            for row in rows:
                assert row['reference_verified']
                close(row['reference_estimate'], row['estimate'])
                assert len(row['estimation_timings']) == 7
                close(statistics.median(row['estimation_timings']), row['estimation_seconds'])
                ce_times.append(statistics.median(row['estimation_timings']) * 1000)
                a, b = max(row['estimate'], 1), max(row['truth'], 1)
                errors.append(max(a / b, b / a))
                close(row['qerror'], errors[-1])
            build = run['final_builds'][method]
            assert build['seed'] == seed and int(build['command'][4]) == seed
            state = Path(build['state'])
            counts = Path(str(state) + '.counts')
            assert sha(state) == build['state_sha256'] and sha(counts) == build['counts_sha256']
            actual_bytes = state.stat().st_size + counts.stat().st_size
            assert actual_bytes == build['state_bytes']
            assert build['rows_per_table'] == (run['allocation']['selected_rows'] if method == 'block_matched' else 8192)
            qs = statistics.quantiles(errors, n=100, method='inclusive')
            values = dict(build_seconds=build['native_stages']['total'] + build['compaction']['compaction_seconds'],
                state_mib=actual_bytes / 2**20, mean_ce_ms=statistics.mean(ce_times),
                q_mean=statistics.mean(errors), q_median=statistics.median(errors), q_p95=qs[94], q_p99=qs[98])
            for k in KEYS:
                close(values[k], run['metrics'][method][k])
            override = overrides.get((ds, seed, method))
            if override:
                oldpath, newpath = Path(override['original_build']), Path(override['replacement_build'])
                assert sha(oldpath) == override['original_sha256']
                assert sha(newpath) == override['replacement_sha256']
                old, new = json.loads(oldpath.read_text()), json.loads(newpath.read_text())
                assert old['state_sha256'] == new['state_sha256'] and old['counts_sha256'] == new['counts_sha256']
                assert old['command'][:2] == new['command'][:2] and old['command'][3:] == new['command'][3:]
                assert sha(new['state']) == new['state_sha256']
                assert new['seed'] == seed
                values['build_seconds'] = new['native_stages']['total'] + new['compaction']['compaction_seconds']
                close(values['build_seconds'], new['build_seconds'])
            computed[ds, seed, method] = values
            checked += len(rows)
            checked_configs += 1
        cc = run['metrics']['conditional']['state_bytes']
        large = run['metrics']['block_matched']['state_bytes']
        assert cc == run['allocation']['target_bytes']
        assert large == run['allocation']['selected_bytes'] and .999 <= large / cc <= 1
    assert checked == 11760 and checked_configs == 120
    audit = json.loads((OUT / 'filtered_frequency_audit.json').read_text())
    assert audit['seeds'] == seeds and len(audit['rows']) == 12
    lines = (OUT / 'filtered_frequency_tables.tex').read_text().splitlines()
    displayed = [line for line in lines if line.startswith(('CC+sampling &', 'Sampling only &', 'Sampling only (larger budget) &'))]
    assert len(displayed) == 12
    assert not any('TPC' in line for line in lines)
    details = []
    for entry, line in zip(audit['rows'], displayed):
        ds, method = entry['dataset'], entry['method']
        assert entry['runs'] == 10
        dataset_summary = next(r for r in campaign['datasets'] if r['dataset'] == ds)
        assert dataset_summary['seeds'] == seeds
        assert set(r['seed'] for r in dataset_summary['runs']) == set(seeds)
        cells = line.removesuffix(r' \\').split(' & ')[1:]
        cells = [cell.replace(r'$^{\dagger}$', '') for cell in cells]
        expected = []
        stats = {}
        for k in KEYS:
            values = [computed[ds, seed, method][k] for seed in seeds]
            mean = statistics.mean(values)
            close(mean, entry[k])
            close(mean, dataset_summary['means'][method][k])
            expected.append(f'{mean:.3f}' if abs(mean) < 10000 else f'{mean:.0f}')
            stats[k] = dict(mean=mean, standard_deviation=statistics.stdev(values), minimum=min(values), maximum=max(values))
        assert cells == expected
        details.append(dict(dataset=ds, method=method, statistics=stats))
    before = (OUT / 'before_ten_seed_frequency_20261125/main.tex').read_text()
    after = (OUT / 'main.tex').read_text()
    related_work_inserted = r'\input{related_work.tex}' in after
    prefix = after.split('% FILTERED_FREQUENCY_START')[0]
    if related_work_inserted:
        prefix = prefix.replace(r'\label{sec:spectral-partitions}', '')
        prefix = prefix.replace('\\input{related_work.tex}\n\n', '')
    assert before.split('% FILTERED_FREQUENCY_START')[0] == prefix
    tail = r'\subsection{Limits and Reproducibility}'
    after_tail = after.split(tail, 1)[1]
    if related_work_inserted:
        assert after.count(r'\input{related_work.tex}') == 1
        after_tail = after_tail.replace('\\input{related_work.tex}\n\n', '')
        after_tail = after_tail.replace(r'\setlength{\bibsep}{0.8pt}', r'\setlength{\bibsep}{1pt}')
        after_tail = after_tail.replace('\\clearpage\n\\setlength{\\bibsep}{1pt}', '\\clearpage\n\\balance\\setlength{\\bibsep}{1pt}')
    assert before.split(tail, 1)[1] == after_tail
    assert not re.search(r'Overfull|Float too large|undefined references|undefined citations', (OUT / 'main.log').read_text(), re.I)
    pdf = OUT / 'main.pdf'
    reader = PdfReader(pdf)
    text = re.sub(r'\s+', ' ', '\n'.join(page.extract_text() for page in reader.pages))
    assert '10 runs' in text and 'averaged run quantiles' in text
    result = dict(status='passed', configurations=12, seeds=seeds, runs_per_configuration=10,
        measured_configurations_checked=120, estimates_checked=11760, numeric_values_verified=84,
        all_per_run_statistics_independently_recomputed=True, all_table_values_are_means_of_ten_run_statistics=True,
        memory_matching_max_slack_fraction=max_slack, budget_overruns=0,
        manuscript_outside_section_unchanged=not related_work_inserted,
        existing_manuscript_preserved_except_requested_related_work=related_work_inserted,
        no_overfull_boxes=True,
        pages=len(reader.pages), pdf_sha256=sha(pdf), visual_review='pending')
    if overrides:
        result['identical_state_build_replacements'] = len(overrides)
        result['original_interrupted_measurement_preserved'] = True
    if policy.get('build_outlier'):
        note = policy['build_outlier']
        assert note['original_retained_in_averages'] and note['same_synopsis']
        original = json.loads((source.parent / note['original_build']).read_text())
        diagnostic = json.loads((source.parent / note['diagnostic_build']).read_text())
        assert original['state_sha256'] == diagnostic['state_sha256']
        assert original['counts_sha256'] == diagnostic['counts_sha256']
        assert sha(diagnostic['state']) == diagnostic['state_sha256']
        close(original['build_seconds'], note['original_seconds'])
        close(diagnostic['build_seconds'], note['diagnostic_seconds'])
        result['construction_outlier_retained_and_annotated'] = True
    (OUT / 'filtered_frequency_validation.json').write_text(json.dumps(result, indent=2) + '\n')
    (source.parent / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    (source.parent / 'aggregate_statistics.json').write_text(json.dumps(details, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
