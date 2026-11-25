"""Independently verify the byte-matched evidence and displayed paper values."""
from pathlib import Path
import hashlib
import json
import math
import re
import statistics
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'output/pdf/profile_partitions_clean_source'


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    policy = json.loads((OUT / 'filtered_frequency_policy.json').read_text())
    if policy.get('experiment') == 'ten_seeds':
        from verify_count_providers_ten_seeds import main as verify_ten_seeds
        return verify_ten_seeds()
    source = ROOT / policy['comparison']
    assert sha(source) == policy['sha256']
    campaign = json.loads(source.read_text())
    assert campaign['status'] == 'complete'
    assert sha(ROOT / 'full_scale_benchmark/memory_matched_count_providers.py') == campaign['driver_sha256']
    selected = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    lines = (OUT / 'filtered_frequency_tables.tex').read_text().splitlines()
    displayed = [l for l in lines if l.startswith(('CC+sampling &', 'Sampling only &', 'Sampling only (larger budget) &'))]
    assert len(displayed) == 12
    assert not any('TPC' in line for line in lines)
    query_count = 0
    max_slack = 0
    for rec in campaign['datasets']:
        assert rec['status'] == 'complete'
        assert rec['same_partitions_verified'] and rec['cc_estimate_parity_verified']
        cc_bytes = rec['metrics']['conditional']['state_bytes']
        sample_bytes = rec['metrics']['block']['state_bytes']
        assert .999 <= sample_bytes / cc_bytes <= 1
        max_slack = max(max_slack, 1 - sample_bytes / cc_bytes)
        assert rec['metrics']['block']['rows_per_table'] > 8192
        ids = lambda rows: [(r['index'], r['sql'], r['truth']) for r in rows]
        assert ids(rec['rows']['conditional']) == ids(rec['rows']['block'])
        oldmeta = selected[rec['dataset']]['sources']['conditional']
        oldpath = Path(oldmeta['source'])
        assert sha(oldpath) == oldmeta['sha256']
        previous = json.loads(oldpath.read_text())['rows']
        assert ids(previous) == ids(rec['rows']['conditional'])
        for old, fresh in zip(previous, rec['rows']['conditional']):
            assert math.isclose(old['estimate'], fresh['estimate'], rel_tol=1e-8, abs_tol=1e-6)
        for method in ('conditional', 'block'):
            metrics = rec['metrics'][method]
            builds = rec['final_builds'][method]
            assert len(builds) == 3
            assert len({b['state_sha256'] for b in builds}) == 1
            assert len({b['counts_sha256'] for b in builds}) == 1
            build_times = []
            for b in builds:
                state = Path(b['state'])
                counts = Path(str(state) + '.counts')
                assert sha(state) == b['state_sha256'] and sha(counts) == b['counts_sha256']
                assert state.stat().st_size + counts.stat().st_size == metrics['state_bytes']
                build_times.append(b['native_stages']['total'] + b['compaction']['compaction_seconds'])
            assert statistics.median(build_times) == metrics['build_seconds']
            errors = []
            times = []
            for row in rec['rows'][method]:
                assert row['reference_verified']
                assert math.isclose(row['reference_estimate'], row['estimate'], rel_tol=1e-8, abs_tol=1e-6)
                assert len(row['estimation_timings']) == 7
                assert statistics.median(row['estimation_timings']) == row['estimation_seconds']
                a, b = max(row['estimate'], 1), max(row['truth'], 1)
                errors.append(max(a / b, b / a))
                times.append(row['estimation_seconds'] * 1000)
            quantiles = statistics.quantiles(errors, n=100, method='inclusive')
            values = [statistics.median(build_times), metrics['state_bytes'] / 2**20,
                      statistics.mean(times), statistics.mean(errors), statistics.median(errors), quantiles[94], quantiles[98]]
            keys = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')
            for key, value in zip(keys, values):
                assert math.isclose(metrics[key], value, rel_tol=1e-12, abs_tol=1e-8)
            query_count += len(errors)
    assert query_count == 784
    baseline_path = ROOT / policy['baseline_audit']
    assert sha(baseline_path) == policy['baseline_audit_sha256']
    originals = {(r['dataset'], r['method']): r for r in json.loads(baseline_path.read_text())['rows']}
    audit = json.loads((OUT / 'filtered_frequency_audit.json').read_text())
    assert len(audit['rows']) == 12
    records = {r['dataset']: r for r in campaign['datasets']}
    original_queries = 0
    for row, line in zip(audit['rows'], displayed):
        if row['method'] == 'block_matched':
            values = records[row['dataset']]['metrics']['block']
        else:
            values = originals[row['dataset'], row['method']]
            assert row == values
            oldpath = Path(row['source'])
            if not oldpath.is_absolute():
                oldpath = ROOT / oldpath
            assert sha(oldpath) == row['sha256']
            rec = json.loads(oldpath.read_text())
            errors = [max(max(r['estimate'], 1) / max(r['truth'], 1), max(r['truth'], 1) / max(r['estimate'], 1)) for r in rec['rows']]
            qs = statistics.quantiles(errors, n=100, method='inclusive')
            assert math.isclose(statistics.mean(errors), row['q_mean'], abs_tol=1e-8)
            assert math.isclose(statistics.median(errors), row['q_median'], abs_tol=1e-8)
            assert math.isclose(qs[94], row['q_p95'], abs_tol=1e-7)
            assert math.isclose(qs[98], row['q_p99'], abs_tol=1e-7)
            assert rec['metrics']['preprocessing_seconds'] == row['build_seconds']
            assert math.isclose(statistics.mean(r['estimation_seconds'] * 1000 for r in rec['rows']), row['mean_ce_ms'], abs_tol=1e-9)
            original_queries += len(errors)
        keys = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')
        cells = line.removesuffix(r' \\').split(' & ')[1:]
        assert cells == [f'{values[k]:.3f}' if abs(values[k]) < 10000 else f'{values[k]:.0f}' for k in keys]
    before = (OUT / 'before_memory_matched_frequency_20261125/main.tex').read_text()
    after = (OUT / 'main.tex').read_text()
    assert before.split('% FILTERED_FREQUENCY_START')[0] == after.split('% FILTERED_FREQUENCY_START')[0]
    tail = r'\subsection{Limits and Reproducibility}'
    assert before.split(tail, 1)[1] == after.split(tail, 1)[1]
    assert not re.search(r'Overfull|Float too large|undefined references|undefined citations', (OUT / 'main.log').read_text(), re.I)
    pdf = OUT / 'main.pdf'
    reader = PdfReader(pdf)
    text = '\n'.join(p.extract_text() for p in reader.pages)
    assert 'Sampling only (larger budget)' in text
    result = dict(status='passed', datasets=4, rows=12, numeric_values_verified=84,
        original_rows_restored=8, original_query_records_checked=original_queries,
        estimates_verified=784, cc_parity_queries=392, partition_parity=True,
        final_states_reproducible_across_three_builds=True,
        max_budget_slack_fraction=max_slack, budget_overruns=0,
        manuscript_outside_section_unchanged=True, no_overfull_boxes=True,
        pages=len(reader.pages), pdf_sha256=sha(pdf), visual_review='pending')
    (OUT / 'filtered_frequency_validation.json').write_text(json.dumps(result, indent=2) + '\n')
    (source.parent / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
