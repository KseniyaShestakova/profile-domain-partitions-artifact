# Paired E2E speed-ups: baseline / block-only C++

Each query uses the median of its recorded successful execution repetitions. Pair only queries for which all configured repetitions succeeded in both runs; verify SQL and truth. Geometric mean, median and P95 summarize per-query baseline/ours ratios, not ratios of aggregate times. Values above one favor ours.
These are descriptive cross-run ratios: ours was rerun with block-only sampling; baseline times are historical. † marks older adapted implementations. Repetition counts, timeouts and timing environments can differ. Small differences do not establish a repeatable advantage. Missing/failed queries are excluded, not assigned zero time. PRICE accuracy-only and unavailable methods have no ratios.

## STATS-CEB

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin | 146/146 | 2.671 | 2.510 | 9.283 |
| BayesCard† | 131/146 | 3.103 | 3.031 | 9.813 |
| DuckDB | 146/146 | 1.197 | 1.113 | 1.734 |
| DeepDB† | 52/146 | 7.110 | 8.163 | 37.635 |
| SumRDF† | 2/146 | 0.924 | 0.933 | 1.052 |
| Wander Join (XDB) | 146/146 | 50.365 | 69.150 | 231.019 |
| LpBound | 146/146 | 5.168 | 5.041 | 22.100 |

## IMDb 1%

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin† | 70/70 | 3.273 | 2.889 | 7.349 |
| BayesCard† | 70/70 | 3.792 | 3.461 | 8.527 |
| DuckDB | 70/70 | 1.271 | 1.235 | 1.677 |
| DeepDB† | 70/70 | 10.885 | 10.820 | 36.430 |
| SumRDF† | 15/70 | 2.613 | 1.494 | 21.441 |
| PRICE† | 70/70 | 11.819 | 11.491 | 35.428 |
| Wander Join (XDB) | 70/70 | 212.253 | 201.829 | 563.822 |
| LpBound† | 70/70 | 13.681 | 13.446 | 41.850 |

## Full IMDb / JOB-light

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin† | 69/70 | 1.132 | 1.119 | 1.249 |
| BayesCard | 70/70 | 1.068 | 1.062 | 1.295 |
| DuckDB | 70/70 | 1.008 | 1.008 | 1.077 |
| DeepDB (C++) | 70/70 | 1.050 | 1.059 | 1.268 |
| DeepDB (Python) | 70/70 | 1.112 | 1.081 | 1.388 |
| Wander Join (XDB) | 70/70 | 4.201 | 3.362 | 15.089 |
| LpBound† | 69/70 | 1.307 | 1.208 | 1.933 |

## Financial

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin† | 106/106 | 3.369 | 4.710 | 10.327 |
| BayesCard† | 90/106 | 4.861 | 7.929 | 14.913 |
| DuckDB | 106/106 | 1.445 | 1.524 | 2.267 |
| DeepDB† | 90/106 | 9.072 | 8.213 | 35.726 |
| PRICE† | 106/106 | 9.443 | 18.227 | 40.669 |
| Wander Join (XDB) | 106/106 | 170.835 | 580.930 | 943.850 |
| LpBound† | 106/106 | 11.517 | 22.849 | 56.918 |

## TPC-H SF 0.01

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin† | 51/53 | 2.556 | 2.243 | 4.839 |
| BayesCard† | 53/53 | 5.109 | 5.516 | 9.973 |
| DuckDB | 53/53 | 1.365 | 1.322 | 1.804 |
| DeepDB† | 53/53 | 4.419 | 4.076 | 9.183 |
| PRICE† | 53/53 | 14.028 | 16.689 | 32.970 |
| Wander Join (XDB) | 53/53 | 409.523 | 525.403 | 755.419 |
| LpBound† | 53/53 | 15.146 | 17.021 | 35.617 |

## TPC-H SF 0.1

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin† | 51/53 | 1.400 | 1.348 | 2.002 |
| BayesCard† | 53/53 | 2.168 | 2.168 | 4.110 |
| DuckDB | 53/53 | 1.116 | 1.130 | 1.245 |
| DeepDB† | 53/53 | 1.846 | 1.902 | 3.068 |
| PRICE† | 53/53 | 4.487 | 4.423 | 10.982 |
| Wander Join (XDB) | 53/53 | 84.436 | 115.380 | 212.944 |
| LpBound† | 53/53 | 4.166 | 4.593 | 9.569 |

## TPC-DS SF 1

| Baseline | Matched queries | G-mean | Median | P95 |
|---|---:|---:|---:|---:|
| FactorJoin† | 120/120 | 1.531 | 1.377 | 3.423 |
| BayesCard† | 120/120 | 1.283 | 1.208 | 2.644 |
| DuckDB | 120/120 | 1.031 | 1.029 | 1.137 |
| DeepDB† | 120/120 | 1.978 | 1.705 | 5.782 |
| PRICE† | 120/120 | 2.002 | 1.790 | 5.412 |
| Wander Join (XDB) | 120/120 | 20.244 | 16.953 | 86.185 |
| LpBound† | 120/120 | 2.167 | 1.918 | 6.943 |

