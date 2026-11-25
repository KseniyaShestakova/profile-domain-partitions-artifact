"""Byte-matched CC versus larger block-stratified samples, four real datasets.

Run with reproduction/benchmark_exclusive.py and CARDEST_BUILD_DIR set to the
preserved build. Budget calibration sees serialized bytes only, never errors.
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


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()


def save(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def run_build(directory, source, role_file, method, rows, cap):
    directory.mkdir(parents=True, exist_ok=True)
    saved = directory / 'build.json'
    if saved.exists():
        rec = json.loads(saved.read_text())
        assert (rec['method'], rec['rows_per_table'], rec['cap']) == (method, rows, cap)
        assert sha(Path(rec['state'])) == rec['state_sha256']
        return rec
    raw = directory / 'raw.bin'
    command = [str(executable('cardest_preprocess_benchmark')), str(source), str(raw),
               '0', '17', 'degree_preserved', method, str(rows)]
    if method == 'block':
        command += ['--packed-output']
        packed = Path(str(raw) + '.packed')
    else:
        command += ['--byte-budget=' + str(cap)]
        packed = raw
    tick = time.perf_counter()
    child = subprocess.run(command, text=True, capture_output=True, check=True)
    (directory / 'build.stdout').write_text(child.stdout)
    (directory / 'build.stderr').write_text(child.stderr)
    stages = [json.loads(l) for l in child.stdout.splitlines()]
    assert len(stages) == 1
    state = directory / 'synopsis.bin'
    compact_command = [str(executable('cardest_compact')), str(packed), str(role_file), str(state)]
    compact = json.loads(subprocess.check_output(compact_command, text=True))
    rec = dict(method=method, rows_per_table=rows, cap=cap, command=command,
        compact_command=compact_command, native_stages=stages[0], compaction=compact,
        native_construction_seconds=stages[0]['total'] + compact['compaction_seconds'],
        process_wall_seconds=time.perf_counter() - tick,
        state=str(state), state_bytes=state.stat().st_size + Path(str(state) + '.counts').stat().st_size,
        state_sha256=sha(state), counts_sha256=sha(Path(str(state) + '.counts')))
    assert rec['state_bytes'] == compact['after_bytes']
    save(saved, rec)
    return rec


def worker(dataset, destination):
    out = destination / dataset
    out.mkdir(parents=True, exist_ok=True)
    final_path = out / 'comparison.json'
    if final_path.exists():
        result = json.loads(final_path.read_text())
        assert result['status'] == 'complete'
        print('PRESERVED', dataset, flush=True)
        return result
    selected = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    prior = {}
    for method in ('conditional', 'block'):
        meta = selected[dataset]['sources'][method]
        path = Path(meta['source'])
        assert sha(path) == meta['sha256']
        prior[method] = json.loads(path.read_text())
    cap = prior['conditional']['metrics']['synopsis_budget_bytes']
    source = HERE / 'results/historical_partitions_optimized_20261124' / dataset / 'source.bin'
    reference_path = source.parent / 'degree_preserved/result.json'
    old_reference = json.loads(reference_path.read_text())
    assert sha(source) == old_reference['source_sha256']
    roles = roles_from_fixture(source)
    role_file = out / 'roles.txt'
    role_file.write_text(str(len(roles)) + '\n' + '\n'.join(
        json.dumps(d) + ' ' + str(len(rs)) + '\n' + '\n'.join(
            json.dumps(t) + ' ' + json.dumps(c) for t, c in rs) for d, rs in roles.items()) + '\n')
    full_maps, _ = full.read_synopsis(reference_path.parent / 'synopsis.bin')
    print('CC CALIBRATION', dataset, flush=True)
    cc = run_build(out / 'calibration/cc', source, role_file, 'conditional_budget', 8192, cap)
    target = cc['state_bytes']
    compact_prior = json.loads((ROOT / 'output/pdf/vldb_paper/cc_baseline_comparison.json').read_text())
    expected = round(next(r['metrics']['state_mib'] for r in compact_prior['datasets'][dataset]['rows']
                          if r['method'] == 'conditional') * 2**20)
    assert target == expected, (dataset, target, expected)
    trials = []

    def trial(n):
        record = run_build(out / ('calibration/sample_' + str(n)), source, role_file, 'block', n, cap)
        trials.append(dict(rows=n, bytes=record['state_bytes'], path=str(out / ('calibration/sample_' + str(n)) / 'build.json')))
        print('SIZE', dataset, n, record['state_bytes'], '/', target, flush=True)
        save(out / 'budget_search.json', dict(target_bytes=target, criterion='Largest tested feasible common row cap; stop at >=99.9% fill or adjacent row caps', trials=trials))
        return record

    low_n = 8192
    low = trial(low_n)
    assert low['state_bytes'] < target
    high_n = max(low_n + 1, math.ceil(low_n * target / low['state_bytes'] * 1.05))
    high = trial(high_n)
    while high['state_bytes'] <= target:
        low_n, low = high_n, high
        if low['state_bytes'] >= target * .999:
            break
        high_n *= 2
        high = trial(high_n)
    for _ in range(24):
        if low['state_bytes'] >= target * .999 or high_n - low_n <= 1:
            break
        # Secant interpolation uses byte size only; clamp to shrink the bracket.
        step = (target - low['state_bytes']) / (high['state_bytes'] - low['state_bytes'])
        n = max(low_n + 1, min(high_n - 1, int(low_n + step * (high_n - low_n))))
        candidate = trial(n)
        if candidate['state_bytes'] <= target:
            low_n, low = n, candidate
        else:
            high_n, high = n, candidate
    assert low_n > 8192 and .999 <= low['state_bytes'] / target <= 1
    print('MATCHED', dataset, low_n, low['state_bytes'] / target, flush=True)
    final = {'conditional': [], 'block': []}
    for repeat in range(3):
        order = ('conditional', 'block') if (repeat + DATASETS.index(dataset)) % 2 == 0 else ('block', 'conditional')
        for method in order:
            print('FINAL BUILD', dataset, method, repeat, flush=True)
            rec = run_build(out / 'final' / method / str(repeat), source, role_file,
                'conditional_budget' if method == 'conditional' else 'block',
                8192 if method == 'conditional' else low_n, cap)
            assert rec['state_bytes'] == (target if method == 'conditional' else low['state_bytes'])
            final[method].append(rec)
    native.lib.ce_session_open.argtypes = [C.c_char_p, C.POINTER(C.c_void_p)]
    native.lib.ce_session_open.restype = C.c_int
    native.lib.ce_session_estimate.argtypes = [C.c_void_p, C.c_char_p, C.POINTER(C.c_double), C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes = [C.c_void_p]
    native.lib.ce_session_close.restype = None
    handles, references, actual_rows = {}, {}, {}
    result = dict(status='estimating', dataset=dataset, target_bytes=target,
        source_fixture=str(source), source_sha256=old_reference['source_sha256'],
        selected_rows_per_table=low_n, budget_selection_uses_only_bytes=True,
        build_repeats=3, ce_repeats=7, ce_warmups=2, seed=17,
        final_builds=final, rows={'conditional': [], 'block': []},
        reference_result=str(reference_path), reference_result_sha256=sha(reference_path),
        native_library_sha256=sha(native_library()), preprocess_binary_sha256=sha(executable('cardest_preprocess_benchmark')),
        compact_binary_sha256=sha(executable('cardest_compact')),
        environment=dict(platform=platform.platform(), python=sys.version,
            threads={k: os.environ.get(k) for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS')}))
    try:
        for method in final:
            state = Path(final[method][-1]['state'])
            maps, samples = read_packed(state)
            for domain, (keys, labels, sizes) in maps.items():
                original = full_maps[domain]
                positions = np.searchsorted(original[0], keys)
                np.testing.assert_array_equal(keys, original[0][positions])
                np.testing.assert_array_equal(labels, original[1][positions])
                np.testing.assert_array_equal(sizes, original[2])
            summaries = read_counts(Path(str(state) + '.counts'))
            assert summaries or method == 'block'
            if method == 'block':
                assert not summaries
            references[method] = HybridReference(maps, samples, summaries, roles)
            actual_rows[method] = {t: len(a['__w']) for t, a in samples.items()}
            handle = C.c_void_p()
            native.call('ce_session_open', str(state).encode(), C.byref(handle))
            handles[method] = handle
        ids = lambda rs: [(r['index'], r['sql'], r['truth']) for r in rs]
        assert ids(prior['conditional']['rows']) == ids(prior['block']['rows'])
        for index, old in enumerate(prior['conditional']['rows']):
            query = parse_saved_sql(old['sql'], roles)
            times = {m: [] for m in final}
            values = {m: [] for m in final}
            for repeat in range(9):
                order = ('conditional', 'block') if (index + repeat) % 2 == 0 else ('block', 'conditional')
                for method in order:
                    value = C.c_double()
                    cache = C.c_size_t()
                    tick = time.perf_counter_ns()
                    native.call('ce_session_estimate', handles[method], query_text(query).encode(), C.byref(value), C.byref(cache))
                    seconds = (time.perf_counter_ns() - tick) * 1e-9
                    if repeat >= 2:
                        times[method].append(seconds)
                        values[method].append(value.value)
            for method in final:
                estimate = values[method][-1]
                assert math.isfinite(estimate) and estimate >= 0
                assert all(v == estimate for v in values[method])
                reference = references[method].estimate(query)
                assert reference is not None
                assert math.isclose(reference[0], estimate, rel_tol=1e-8, abs_tol=1e-6), (dataset, method, index, reference[0], estimate)
                if method == 'conditional':
                    assert math.isclose(old['estimate'], estimate, rel_tol=1e-8, abs_tol=1e-6), (dataset, index, old['estimate'], estimate)
                result['rows'][method].append(dict(index=old['index'], sql=old['sql'], truth=old['truth'],
                    estimate=estimate, qerror=qerror(estimate, old['truth']), estimation_timings=times[method],
                    estimation_seconds=statistics.median(times[method]), reference_estimate=reference[0], reference_verified=True))
        result['metrics'] = {}
        for method in final:
            q = [r['qerror'] for r in result['rows'][method]]
            result['metrics'][method] = dict(
                build_seconds=statistics.median(r['native_construction_seconds'] for r in final[method]),
                state_bytes=final[method][-1]['state_bytes'],
                state_mib=final[method][-1]['state_bytes'] / 2**20,
                rows_per_table=8192 if method == 'conditional' else low_n,
                actual_sample_rows=actual_rows[method],
                mean_ce_ms=statistics.mean(r['estimation_seconds'] * 1000 for r in result['rows'][method]),
                q_mean=statistics.mean(q), q_median=statistics.median(q),
                q_p95=float(np.quantile(q, .95)), q_p99=float(np.quantile(q, .99)))
        result['status'] = 'complete'
        result['same_partitions_verified'] = True
        result['cc_estimate_parity_verified'] = True
        print('COMPLETE', dataset, result['metrics'], flush=True)
    finally:
        for handle in handles.values():
            native.lib.ce_session_close(handle)
        save(final_path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    destination = args.output.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    results = []
    for dataset in DATASETS:
        results.append(worker(dataset, destination))
        save(destination / 'comparison.json', dict(status='complete' if len(results) == 4 else 'running',
            driver_sha256=sha(Path(__file__)), datasets=results))


if __name__ == '__main__':
    main()
