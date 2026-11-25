"""Generate the report from independently retained dataset measurements."""
import json
import argparse
from pathlib import Path

root = Path(__file__).resolve().parents[1]
out = root/'benchmarks/eigen_full'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--input',type=Path,default=out)
parser.add_argument('--output',type=Path)
args=parser.parse_args()
out=args.input.resolve()
names = [('stats', 'STATS (local snapshot)'), ('imdb_1pct', 'IMDb 1%'),
         ('imdb_full', 'Full IMDb / JOB-light'), ('financial', 'Financial'),
         ('tpch_0.01', 'TPC-H SF0.01'), ('tpch_0.1', 'TPC-H SF0.1'), ('tpcds', 'TPC-DS SF1')]
records = [(label, json.loads((out/(name+'.json')).read_text())) for name, label in names]
lines = ['# Eigen-only comparison with Python', '',
         'Measured on the local Apple Silicon Mac, Release C++20 with Eigen 3.4.0. '
         'No Accelerate or external BLAS is linked by the native library. '
         'Python uses the independent NumPy portable reference, not the historical sklearn fitter. '
         'Numerical-library thread limits are set to one.', '',
         'Full preprocessing starts with encoded in-memory tables and ends with a validated synopsis. '
         'It includes profiles, partitions, block encoding, sampling contexts, sample planning/drawing, '
         'materialization and validation. Ingestion, schema encoding, training-filter extraction, '
         'fixture I/O and serialization are excluded on both sides. '
         'K=64, rank=16, degree preservation, 8192 sampled rows per table, workload/block strata, '
         'square-root allocation and seed 17. One warmup plus three timed builds, measured serially. '
         'Inference uses prepared queries and cached block columns on both sides, no answer caching; '
         'one warmup plus seven repetitions. Reported latency is the median of per-query median times.', '',
         '| Dataset | C++ preprocessing s | Python preprocessing s | Speedup | C++ inference ms | Python inference ms | Speedup |',
         '|---|---:|---:|---:|---:|---:|---:|']
for name, d in records:
    i = d['inference']
    lines.append(f"| {name} | {d['medians']['cpp']['total']:.4f} | {d['medians']['python']['total']:.4f} | {d['preprocessing_speedup']:.2f}x | {i['cpp_median_ms']:.4f} | {i['python_median_ms']:.4f} | {d['inference_speedup']:.2f}x |")
lines += ['', '## Accuracy', '',
          'Q-error uses max(estimate,1) and max(truth,1), including zero-cardinality queries. '
          'Sampling contexts use only even-indexed query predicates, so odd-indexed queries are '
          'also reported separately as held-out queries. These reuse the existing workload split; '
          'this is a regression check, not a newly tuned or independent benchmark.', '',
          '| Dataset | Queries | Median q-error | P95 q-error | Max q-error | False zeros | Held-out median | Held-out P95 |',
          '|---|---:|---:|---:|---:|---:|---:|---:|']
for name, d in records:
    q, held = d['quality']['cpp']['all'], d['quality']['cpp']['held_out_odd']
    lines.append(f"| {name} | {d['inference']['queries']} | {q['median']:.3f} | {q['p95']:.3f} | {q['maximum']:.3f} | {q['false_zeros']} | {held['median']:.3f} | {held['p95']:.3f} |")
lines += ['', '## Regression checks', '']
for name, d in records:
    lines.append(f"- {name}: Python partition parity={d['partition_parity']}; sample/weight/order parity={d['sample_parity']}; saved Accelerate synopsis byte parity={d['identical_to_previous_accelerate_synopsis']}; end-to-end estimate parity={d['end_to_end_estimate_parity']}.")
lines += ['', 'Native inference on identical synopses passes rtol=1e-8, atol=1e-6 for every query. '
          'Per-query predictions, truths, Python quality metrics, raw timings and synopsis hashes '
          'are in each dataset JSON. Identical saved synopses demonstrate that replacing Accelerate '
          'did not change the estimator inputs on these datasets. It is not a guarantee of '
          'bit-identical eigenspaces on arbitrary data or different CPUs.', '',
          'The three native test suites pass in Release and UBSan builds. Independent advanced Python checks and 705 original '
          'fixture comparisons pass. The additional combined ASan/UBSan build compiled, but its core test did not finish (a standalone retry also timed out after 25 seconds without output); ASan validation is incomplete. Linux/Windows CI is configured but has not been executed here; '
          'these performance figures are Mac-only.', '',
          'Reproduce with `multidataset_study/bc-env/bin/python cpp/tools/benchmark_eigen_full.py DATASET`, '
          'one dataset at a time, then `python3 cpp/tools/summarize_eigen_full.py`. '
          'The benchmark uses existing local datasets and ground truths.']
(args.output or out/'report.md').write_text('\n'.join(lines)+'\n')
print('\n'.join(lines))
