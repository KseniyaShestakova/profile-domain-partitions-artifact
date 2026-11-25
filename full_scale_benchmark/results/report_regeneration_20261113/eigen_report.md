# Eigen-only comparison with Python

Measured on the local Apple Silicon Mac, Release C++20 with Eigen 3.4.0. No Accelerate or external BLAS is linked by the native library. Python uses the independent NumPy portable reference, not the historical sklearn fitter. Numerical-library thread limits are set to one.

Full preprocessing starts with encoded in-memory tables and ends with a validated synopsis. It includes profiles, partitions, block encoding, sampling contexts, sample planning/drawing, materialization and validation. Ingestion, schema encoding, training-filter extraction, fixture I/O and serialization are excluded on both sides. K=64, rank=16, degree preservation, 8192 sampled rows per table, workload/block strata, square-root allocation and seed 17. One warmup plus three timed builds, measured serially. Inference uses prepared queries and cached block columns on both sides, no answer caching; one warmup plus seven repetitions. Reported latency is the median of per-query median times.

| Dataset | C++ preprocessing s | Python preprocessing s | Speedup | C++ inference ms | Python inference ms | Speedup |
|---|---:|---:|---:|---:|---:|---:|
| STATS (local snapshot) | 0.9178 | 2.4058 | 2.62x | 0.0975 | 0.2240 | 2.30x |
| IMDb 1% | 0.1171 | 0.6710 | 5.73x | 0.0622 | 0.1535 | 2.47x |
| Full IMDb / JOB-light | 4.3299 | 49.3682 | 11.40x | 0.0629 | 0.1541 | 2.45x |
| Financial | 0.2089 | 0.8371 | 4.01x | 0.0216 | 0.0885 | 4.10x |
| TPC-H SF0.01 | 0.0546 | 0.3086 | 5.65x | 0.0218 | 0.0777 | 3.56x |
| TPC-H SF0.1 | 0.2523 | 1.1709 | 4.64x | 0.0295 | 0.0837 | 2.84x |
| TPC-DS SF1 | 3.7936 | 12.1319 | 3.20x | 0.0265 | 0.0744 | 2.80x |

## Accuracy

Q-error uses max(estimate,1) and max(truth,1), including zero-cardinality queries. Sampling contexts use only even-indexed query predicates, so odd-indexed queries are also reported separately as held-out queries. These reuse the existing workload split; this is a regression check, not a newly tuned or independent benchmark.

| Dataset | Queries | Median q-error | P95 q-error | Max q-error | False zeros | Held-out median | Held-out P95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| STATS (local snapshot) | 146 | 1.144 | 5.077 | 49.542 | 0 | 1.176 | 4.688 |
| IMDb 1% | 70 | 1.036 | 2.781 | 20.414 | 0 | 1.040 | 1.488 |
| Full IMDb / JOB-light | 70 | 1.072 | 1.826 | 33.000 | 0 | 1.078 | 1.704 |
| Financial | 106 | 1.007 | 1.256 | 2.333 | 0 | 1.006 | 1.423 |
| TPC-H SF0.01 | 53 | 1.006 | 1.023 | 1.027 | 0 | 1.004 | 1.013 |
| TPC-H SF0.1 | 53 | 1.007 | 1.021 | 1.026 | 0 | 1.010 | 1.021 |
| TPC-DS SF1 | 120 | 1.004 | 1.040 | 1.082 | 0 | 1.004 | 1.041 |

## Regression checks

- STATS (local snapshot): Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.
- IMDb 1%: Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.
- Full IMDb / JOB-light: Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.
- Financial: Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.
- TPC-H SF0.01: Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.
- TPC-H SF0.1: Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.
- TPC-DS SF1: Python partition parity=True; sample/weight/order parity=True; saved Accelerate synopsis byte parity=True; end-to-end estimate parity=True.

Native inference on identical synopses passes rtol=1e-8, atol=1e-6 for every query. Per-query predictions, truths, Python quality metrics, raw timings and synopsis hashes are in each dataset JSON. Identical saved synopses demonstrate that replacing Accelerate did not change the estimator inputs on these datasets. It is not a guarantee of bit-identical eigenspaces on arbitrary data or different CPUs.

The three native test suites pass in Release and UBSan builds. Independent advanced Python checks and 705 original fixture comparisons pass. The additional combined ASan/UBSan build compiled, but its core test did not finish (a standalone retry also timed out after 25 seconds without output); ASan validation is incomplete. Linux/Windows CI is configured but has not been executed here; these performance figures are Mac-only.

Reproduce with `multidataset_study/bc-env/bin/python cpp/tools/benchmark_eigen_full.py DATASET`, one dataset at a time, then `python3 cpp/tools/summarize_eigen_full.py`. The benchmark uses existing local datasets and ground truths.
