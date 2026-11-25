"""Matched synthetic spectral fitting: native backend versus NumPy reference."""
import json
import os
from pathlib import Path
import time

for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[key] = '1'

import numpy as np
import native_api as native
import advanced_reference as reference


def main():
    rng = np.random.default_rng(71)
    records = []
    for n, p in ((10000, 27), (100000, 54)):
        degrees = rng.poisson(5, (n, 3)).astype(float)
        profiles = rng.poisson(2, (n, p)).astype(float)
        functions = {'cpp': native.fit, 'python': reference.fit}
        results = {name: fn(degrees, profiles) for name, fn in functions.items()}
        times = {name: [] for name in functions}
        for repeat in range(5):
            # Alternate ordering to reduce systematic timing bias.
            names = list(functions) if repeat % 2 == 0 else list(reversed(functions))
            for name in names:
                start = time.perf_counter()
                functions[name](degrees, profiles)
                times[name].append(time.perf_counter() - start)
        medians = {name: float(np.median(values)) for name, values in times.items()}
        records.append(dict(keys=n, profile_columns=p, seconds=times,
                            median_seconds=medians,
                            speedup=medians['python']/medians['cpp'],
                            identical_labels=bool(np.array_equal(results['cpp'][0], results['python'][0]))))
    report = dict(backend=native.backend_name(), numpy=np.__version__, seed=71,
                  K=64, rank=16, fit_rows=32768, iterations=25,
                  scope='Synthetic spectral fitting only; precomputed profiles; one warmup, five repeats',
                  results=records)
    destination = Path(__file__).resolve().parents[1] / 'benchmarks' / 'eigen_python'
    destination.mkdir(parents=True, exist_ok=True)
    (destination / 'summary.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
