"""Full Eigen/NumPy preprocessing, synopsis parity, quality and inference timing.

Run one dataset per process. Timings exclude ingestion/encoding, training-filter
extraction, fixture I/O and query preparation on both sides.
"""
import argparse
import gc
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path
import benchmark_full_preprocessing as full
import native_api as native
import numpy as np
from build_paths import executable

OUT = full.ROOT / 'cpp/benchmarks/eigen_full'


def encode(sample, maps, domains):
    for domain, roles in domains.items():
        keys, labels, _ = maps[domain]
        for table, column in roles:
            values = sample[table][column]
            valid = np.isfinite(values)
            blocks = np.full(len(values), -1, np.int32)
            blocks[valid] = labels[np.searchsorted(keys, values[valid])]
            sample[table]['__b_' + column] = blocks


def quality(estimates, truth, indices):
    estimates, truth = estimates[indices], truth[indices]
    errors = np.maximum(np.maximum(estimates, 1)/np.maximum(truth, 1),
                        np.maximum(truth, 1)/np.maximum(estimates, 1))
    return dict(median=float(np.median(errors)), p95=float(np.quantile(errors, .95)),
                maximum=float(errors.max()), false_zeros=int(np.sum((truth > 0) & (estimates == 0))))


def run(dataset, repeats):
    assert native.backend_name() == 'Eigen'
    tables, domains, queries, compiled, *_ = full.bench.study.load(dataset)
    training = full.training_filters(compiled, tables)
    result = dict(dataset=dataset, backend=native.backend_name(), seed=17, K=64,
                  rows_per_table=8192, repeats=repeats,
                  source_rows={t: len(df) for t, df in tables.items()},
                  scope=__doc__, runs={})
    print('LOADED', dataset, flush=True)
    with tempfile.TemporaryDirectory(prefix='cardest_eigen_') as temporary:
        temporary = Path(temporary)
        source, output = temporary/'source.bin', temporary/'synopsis.bin'
        full.write_source(source, tables, domains, training)
        child = subprocess.run([str(executable('cardest_preprocess_benchmark')), str(source),
                                str(output), str(repeats), '17'], capture_output=True, text=True, check=True)
        result['runs']['cpp'] = [json.loads(line) for line in child.stdout.splitlines()]
        cpp_maps, cpp_sample = full.read_synopsis(output)
        result['synopsis_sha256'] = hashlib.sha256(output.read_bytes()).hexdigest()
        previous = json.loads((full.ROOT/'cpp/benchmarks/index_optimized'/(dataset+'.json')).read_text())
        result['identical_to_previous_accelerate_synopsis'] = result['synopsis_sha256'] == previous['synopsis_sha256']
        print('CPP', dataset, result['runs']['cpp'][-1]['total'], flush=True)
        runs = []
        for repeat in range(-1, repeats):
            gc.collect()
            maps, sample, timing = full.python_build(tables, domains, training, 17, 'portable')
            runs.append(dict(repeat=repeat, **timing))
            print('PYTHON', dataset, repeat, timing['total'], flush=True)
        result['runs']['python'] = runs
        result['partition_parity'] = all(np.array_equal(a, b) for d in maps for a, b in zip(maps[d], cpp_maps[d]))
        result['sample_parity'] = all(np.array_equal(sample[t][c], cpp_sample[t][c], equal_nan=True)
                                      for t in sample for c in sample[t])
        encode(sample, maps, domains)
        encode(cpp_sample, cpp_maps, domains)
        sizes = {d: a[2] for d, a in maps.items()}
        cpp_sizes = {d: a[2] for d, a in cpp_maps.items()}
        py_estimates = np.array([full.bench.ref.predict(q, sample, sizes) for q in compiled])
        expected = np.array([full.bench.ref.predict(q, cpp_sample, cpp_sizes) for q in compiled])
        py_times = []
        for repeat in range(-1, 7):
            times = []
            for q in compiled:
                start = time.perf_counter()
                full.bench.ref.predict(q, sample, sizes)
                times.append(time.perf_counter()-start)
            if repeat >= 0:
                py_times.append(times)
        # Temporary fixture location avoids overwriting prior benchmark fixtures.
        full.bench.FIX = temporary
        paths = full.bench.write_fixture(cpp_sample, tables, {d:a[0] for d,a in cpp_maps.items()},
                                        {d:a[1] for d,a in cpp_maps.items()}, compiled, expected)
        actual, times, setup, cache = native.inference(*paths, len(compiled), 7)
        assert np.allclose(actual, expected, rtol=1e-8, atol=1e-6), 'Inference replay mismatch'
        result['inference_replay_parity'] = True
        result['end_to_end_estimate_parity'] = bool(np.allclose(actual, py_estimates, rtol=1e-8, atol=1e-6))
        truth = np.array([q['truth'] for q in queries], float)
        result['quality'] = {name: {split: quality(values, truth, indices)
                                   for split, indices in [('all', np.arange(len(queries))),
                                                          ('held_out_odd', np.arange(1, len(queries), 2))]}
                             for name, values in [('cpp', actual), ('python', py_estimates)]}
        result['inference'] = dict(cpp_median_ms=float(np.median(np.median(times, axis=0))*1000),
                                   python_median_ms=float(np.median(np.median(py_times, axis=0))*1000),
                                   cpp_setup_seconds=setup, queries=len(compiled))
        result['estimates'] = dict(cpp=actual.tolist(), python=py_estimates.tolist(), truth=truth.tolist())
    result['medians'] = {name: {k:float(np.median([r[k] for r in runs if r['repeat'] >= 0]))
                              for k in runs[-1] if k != 'repeat'} for name, runs in result['runs'].items()}
    result['preprocessing_speedup'] = result['medians']['python']['total']/result['medians']['cpp']['total']
    result['inference_speedup'] = result['inference']['python_median_ms']/result['inference']['cpp_median_ms']
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/(dataset+'.json')).write_text(json.dumps(result, indent=2)+'\n')
    print('DONE', dataset, result['preprocessing_speedup'], result['inference_speedup'], result['quality'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset')
    parser.add_argument('--repeats', type=int, default=3)
    args = parser.parse_args()
    run(args.dataset, args.repeats)
