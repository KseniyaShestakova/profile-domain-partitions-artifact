"""Ten paired sampling seeds for all twelve Table 6 configurations.

One fresh timed native construction per approach and seed. The larger sampler
is byte-calibrated against that seed's CC state, without looking at query errors.
Run under reproduction/benchmark_exclusive.py with the preserved Eigen build.
"""
import argparse
import ctypes as C
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE / 'deps_legacy'))
sys.path.insert(0, str(HERE / 'reproduction'))
from common import full, qerror, query_text
from build_paths import executable, native_library
import native_api as native
from compact_sampling_states import roles_from_fixture, parse_saved_sql
from conditional_reference import read_packed, HybridReference
from validate_conditional_counts import read_counts
import numpy as np

DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial')
SEEDS = (17, 23, 41, 53, 67, 79, 97, 109, 127, 149)
METHODS = ('conditional', 'block', 'block_matched')
KEYS = ('build_seconds', 'state_mib', 'mean_ce_ms', 'q_mean', 'q_median', 'q_p95', 'q_p99')
INITIAL_CAPS = dict(zip(DATASETS, (8366, 9084, 127742, 9168)))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def build(directory, source, role_file, method, rows, byte_cap, seed):
    directory.mkdir(parents=True, exist_ok=True)
    saved = directory / 'build.json'
    if saved.exists():
        record = json.loads(saved.read_text())
        assert (record['method'], record['rows_per_table'], record['byte_cap'], record['seed']) == (method, rows, byte_cap, seed)
        assert sha(record['state']) == record['state_sha256']
        return record
    raw = directory / 'raw.bin'
    command = [str(executable('cardest_preprocess_benchmark')), str(source), str(raw),
               '0', str(seed), 'degree_preserved', method, str(rows)]
    if method == 'conditional_budget':
        command += ['--byte-budget=' + str(byte_cap)]
        packed = raw
    else:
        command += ['--packed-output']
        packed = Path(str(raw) + '.packed')
    child = subprocess.run(command, text=True, capture_output=True, check=True)
    (directory / 'build.stdout').write_text(child.stdout)
    (directory / 'build.stderr').write_text(child.stderr)
    stages = [json.loads(line) for line in child.stdout.splitlines()]
    assert len(stages) == 1
    state = directory / 'synopsis.bin'
    compact_command = [str(executable('cardest_compact')), str(packed), str(role_file), str(state)]
    compact = json.loads(subprocess.check_output(compact_command, text=True))
    record = dict(method=method, rows_per_table=rows, byte_cap=byte_cap, seed=seed,
        command=command, compact_command=compact_command, native_stages=stages[0], compaction=compact,
        build_seconds=stages[0]['total'] + compact['compaction_seconds'], state=str(state),
        state_bytes=state.stat().st_size + Path(str(state) + '.counts').stat().st_size,
        state_sha256=sha(state), counts_sha256=sha(str(state) + '.counts'))
    assert record['state_bytes'] == compact['after_bytes']
    save(saved, record)
    return record


def calibrate(out, source, roles, cap, seed, initial):
    cc = build(out / 'cc', source, roles, 'conditional_budget', 8192, cap, seed)
    target = cc['state_bytes']
    trials = []

    def trial(n):
        rec = build(out / str(n), source, roles, 'block', n, cap, seed)
        trials.append(dict(rows=n, bytes=rec['state_bytes'], build=str(out / str(n) / 'build.json')))
        save(out / 'search.json', dict(seed=seed, target_bytes=target, uses_query_errors=False, trials=trials))
        return rec

    low_n = 8192
    low = trial(low_n)
    assert low['state_bytes'] < target
    high_n = initial
    high = trial(high_n)
    while high['state_bytes'] <= target:
        low_n, low = high_n, high
        if low['state_bytes'] >= .999 * target:
            break
        high_n = max(high_n + 1, math.ceil(high_n * 1.02))
        high = trial(high_n)
    for _ in range(24):
        if low['state_bytes'] >= .999 * target or high_n - low_n <= 1:
            break
        fraction = (target - low['state_bytes']) / (high['state_bytes'] - low['state_bytes'])
        n = max(low_n + 1, min(high_n - 1, int(low_n + fraction * (high_n - low_n))))
        current = trial(n)
        if current['state_bytes'] <= target:
            low_n, low = n, current
        else:
            high_n, high = n, current
    assert low_n > 8192 and .999 <= low['state_bytes'] / target <= 1
    return dict(target_bytes=target, selected_rows=low_n, selected_bytes=low['state_bytes'],
        fill=low['state_bytes'] / target, trials=trials)


def run_seed(dataset, seed, seed_index, out, source, roles, role_file, cap, full_maps, queries, hashes):
    out.mkdir(parents=True, exist_ok=True)
    path = out / 'result.json'
    if path.exists():
        previous = json.loads(path.read_text())
        assert previous['status'] == 'complete' and previous['implementation_hashes'] == hashes
        print('PRESERVED', dataset, seed, flush=True)
        return previous
    print('CALIBRATE', dataset, seed, flush=True)
    allocation = calibrate(out / 'calibration', source, role_file, cap, seed, INITIAL_CAPS[dataset])
    print('MATCHED', dataset, seed, allocation['selected_rows'], allocation['fill'], flush=True)
    builds = {}
    order = list(METHODS)
    offset = (seed_index + DATASETS.index(dataset)) % 3
    order = order[offset:] + order[:offset]
    for method in order:
        print('BUILD', dataset, seed, method, flush=True)
        builds[method] = build(out / 'final' / method, source, role_file,
            'conditional_budget' if method == 'conditional' else 'block',
            allocation['selected_rows'] if method == 'block_matched' else 8192, cap, seed)
    assert builds['conditional']['state_bytes'] == allocation['target_bytes']
    assert builds['block_matched']['state_bytes'] == allocation['selected_bytes']
    result = dict(status='estimating', dataset=dataset, seed=seed, allocation=allocation,
        final_build_order=order, final_builds=builds, implementation_hashes=hashes,
        source_fixture=str(source), rows={m: [] for m in METHODS}, metrics={})
    handles, refs, samples_by_method = {}, {}, {}
    try:
        for method in METHODS:
            state = Path(builds[method]['state'])
            maps, samples = read_packed(state)
            for domain, (keys, labels, sizes) in maps.items():
                original = full_maps[domain]
                positions = np.searchsorted(original[0], keys)
                np.testing.assert_array_equal(keys, original[0][positions])
                np.testing.assert_array_equal(labels, original[1][positions])
                np.testing.assert_array_equal(sizes, original[2])
            summaries = read_counts(Path(str(state) + '.counts'))
            assert bool(summaries) == (method == 'conditional')
            refs[method] = HybridReference(maps, samples, summaries, roles)
            samples_by_method[method] = {t: len(a['__w']) for t, a in samples.items()}
            handle = C.c_void_p()
            native.call('ce_session_open', str(state).encode(), C.byref(handle))
            handles[method] = handle
        for index, old in enumerate(queries):
            query = parse_saved_sql(old['sql'], roles)
            times = {m: [] for m in METHODS}
            values = {m: [] for m in METHODS}
            for repeat in range(9):
                offset = (index + repeat + seed_index) % 3
                order = list(METHODS)[offset:] + list(METHODS)[:offset]
                for method in order:
                    value = C.c_double()
                    cache = C.c_size_t()
                    tick = time.perf_counter_ns()
                    native.call('ce_session_estimate', handles[method], query_text(query).encode(), C.byref(value), C.byref(cache))
                    seconds = (time.perf_counter_ns() - tick) * 1e-9
                    if repeat >= 2:
                        times[method].append(seconds)
                        values[method].append(value.value)
            for method in METHODS:
                estimate = values[method][-1]
                assert math.isfinite(estimate) and estimate >= 0 and all(v == estimate for v in values[method])
                reference = refs[method].estimate(query)
                assert reference is not None and math.isclose(reference[0], estimate, rel_tol=1e-8, abs_tol=1e-6), (dataset, seed, method, index, estimate, reference)
                result['rows'][method].append(dict(index=old['index'], sql=old['sql'], truth=old['truth'],
                    estimate=estimate, qerror=qerror(estimate, old['truth']),
                    estimation_timings=times[method], estimation_seconds=statistics.median(times[method]),
                    reference_estimate=reference[0], reference_verified=True))
        for method in METHODS:
            errors = [r['qerror'] for r in result['rows'][method]]
            result['metrics'][method] = dict(build_seconds=builds[method]['build_seconds'],
                state_bytes=builds[method]['state_bytes'], state_mib=builds[method]['state_bytes'] / 2**20,
                mean_ce_ms=statistics.mean(r['estimation_seconds'] * 1000 for r in result['rows'][method]),
                q_mean=statistics.mean(errors), q_median=statistics.median(errors),
                q_p95=float(np.quantile(errors, .95)), q_p99=float(np.quantile(errors, .99)),
                rows_per_table=allocation['selected_rows'] if method == 'block_matched' else 8192,
                actual_sample_rows=samples_by_method[method])
        result.update(status='complete', same_partitions_verified=True)
        print('COMPLETE', dataset, seed, {m: round(result['metrics'][m]['q_mean'], 4) for m in METHODS}, flush=True)
    finally:
        for handle in handles.values():
            native.lib.ce_session_close(handle)
        save(path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    sources = [Path(__file__), HERE / 'common.py', HERE / 'reproduction/compact_sampling_states.py',
        HERE / 'reproduction/conditional_reference.py', HERE / 'reproduction/validate_conditional_counts.py',
        executable('cardest_preprocess_benchmark'), executable('cardest_compact'), native_library()]
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in sources}
    selection_path = ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json'
    selection = json.loads(selection_path.read_text())
    protocol = dict(seeds=list(SEEDS), datasets=list(DATASETS), methods=list(METHODS),
        configuration_runs=120, seed_rounds_per_configuration=10,
        build_repeats_per_seed=1, ce_warmups=2, ce_repeats=7,
        aggregation='Arithmetic mean across ten per-run values for every column; q-error quantiles computed within each run before averaging',
        byte_matching='Per-seed CC deployed bytes; larger sampler fills >=99.9% without exceeding; calibration uses bytes only',
        build_boundary='Native construction plus native mapping compaction; input I/O/encoding, startup, serialization/loading, calibration excluded',
        timing_order='Rotate three-method build and inference order across seeds and queries; all three states resident for CE',
        implementation_hashes=hashes, selection_sha256=sha(selection_path),
        environment=dict(platform=platform.platform(), python=sys.version, threads={k: os.environ.get(k) for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','VECLIB_MAXIMUM_THREADS')}))
    existing = destination / 'protocol.json'
    if existing.exists():
        assert json.loads(existing.read_text()) == protocol
    else:
        save(existing, protocol)
    native.lib.ce_session_open.argtypes = [C.c_char_p, C.POINTER(C.c_void_p)]
    native.lib.ce_session_open.restype = C.c_int
    native.lib.ce_session_estimate.argtypes = [C.c_void_p, C.c_char_p, C.POINTER(C.c_double), C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes = [C.c_void_p]
    native.lib.ce_session_close.restype = None
    records = []
    for dataset in DATASETS:
        source = HERE / 'results/historical_partitions_optimized_20261124' / dataset / 'source.bin'
        reference_path = source.parent / 'degree_preserved/result.json'
        reference = json.loads(reference_path.read_text())
        assert sha(source) == reference['source_sha256']
        roles = roles_from_fixture(source)
        dsdir = destination / dataset
        dsdir.mkdir(exist_ok=True)
        role_file = dsdir / 'roles.txt'
        role_file.write_text(str(len(roles)) + '\n' + '\n'.join(json.dumps(d) + ' ' + str(len(rs)) + '\n' + '\n'.join(json.dumps(t) + ' ' + json.dumps(c) for t, c in rs) for d, rs in roles.items()) + '\n')
        full_maps, _ = full.read_synopsis(reference_path.parent / 'synopsis.bin')
        meta = selection[dataset]['sources']['conditional']
        selected_path = ROOT / str(meta['source']).removeprefix('/artifact/')
        _provenance = json.loads((ROOT / 'review/export_provenance.json').read_text())
        _record = next(x for x in _provenance if x['path'] == str(selected_path.relative_to(ROOT)))
        assert sha(selected_path) == _record['exported_sha256']
        selected = json.loads(selected_path.read_text())
        cap = selected['metrics']['synopsis_budget_bytes']
        dataset_records = []
        for i, seed in enumerate(SEEDS):
            rec = run_seed(dataset, seed, i, dsdir / str(seed), source, roles, role_file,
                           cap, full_maps, selected['rows'], hashes)
            records.append(dict(dataset=dataset, seed=seed, path=str(dsdir / str(seed) / 'result.json'), sha256=sha(dsdir / str(seed) / 'result.json')))
            dataset_records.append(rec)
            save(destination / 'progress.json', dict(completed_seed_dataset_rounds=len(records), expected=40, records=records))
        means = {m: {k: statistics.mean(r['metrics'][m][k] for r in dataset_records) for k in KEYS} for m in METHODS}
        save(dsdir / 'summary.json', dict(dataset=dataset, seeds=list(SEEDS), means=means,
            sample_cap_range=[min(r['allocation']['selected_rows'] for r in dataset_records), max(r['allocation']['selected_rows'] for r in dataset_records)],
            runs=[r for r in records if r['dataset'] == dataset]))
    summaries = [json.loads((destination / ds / 'summary.json').read_text()) for ds in DATASETS]
    save(destination / 'comparison.json', dict(status='complete', protocol=protocol, datasets=summaries, runs=records))


if __name__ == '__main__':
    main()
