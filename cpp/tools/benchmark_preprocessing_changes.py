"""Serial before/after spectral fitting; supply the saved pre-change native library.

Input loading/profile construction are excluded. Both native versions receive
identical float64 profiles. sklearn timings compare different fitting algorithms.
"""
import argparse
import ctypes
import json
import time
from pathlib import Path
import advanced_benchmark as bench
import native_api as native
import numpy as np

parser = argparse.ArgumentParser()
parser.add_argument('--before', required=True)
parser.add_argument('datasets', nargs='+')
args = parser.parse_args()
after = native.lib
before = ctypes.CDLL(args.before)
before.ce_error.restype = ctypes.c_char_p
for name, signature in native.signatures.items():
    getattr(before, name).argtypes = signature
    getattr(before, name).restype = ctypes.c_int
out = bench.ROOT / 'cpp/benchmarks/preprocessing_optimized/spectral.json'
results = []
for dataset in args.datasets:
    print('LOAD', dataset, flush=True)
    tables, domains, *_ = bench.study.load(dataset)
    features = bench.native_features(tables, domains)
    del tables
    for protect in (False, True):
        totals = dict(before=0., after=0., python_reference=0., sklearn=0.)
        for domain, (_, D, P) in features.items():
            options = dict(protect=protect)
            outputs = {}
            for label, library in [('before', before), ('after', after)]:
                native.lib = library
                values = []
                for repeat in range(-1, 3):
                    start = time.perf_counter()
                    outputs[label] = native.fit(D, P, **options)
                    if repeat >= 0:
                        values.append(time.perf_counter() - start)
                totals[label] += float(np.median(values))
            assert all(np.array_equal(a, b) for a, b in zip(outputs['before'], outputs['after'])), (dataset, domain, protect)
            start = time.perf_counter()
            py = bench.portable.fit(D, P, **options)
            totals['python_reference'] += time.perf_counter() - start
            assert np.array_equal(py[0], outputs['after'][0]), (dataset, domain, protect)
            if dataset != 'imdb_full':
                times = []
                for repeat in range(-1, 3):
                    start = time.perf_counter()
                    bench.legacy_fit(D, P, 'degree_heavy' if protect else 'degree_preserved')
                    if repeat >= 0:
                        times.append(time.perf_counter() - start)
                totals['sklearn'] += float(np.median(times))
            else:
                totals['sklearn'] = None
        result = dict(dataset=dataset, protect_heavy=protect, seconds=totals,
                      identical_native_labels_projection_centers=True, python_labels_match=True)
        results.append(result)
        out.write_text(json.dumps(results, indent=2))
        print(result, flush=True)
native.lib = after
