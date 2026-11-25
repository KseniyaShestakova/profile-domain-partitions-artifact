# Block-only C++ versus baselines

Ours: degree-preserving spectral, K64, 8192 rows/table, block-only square-root stratified sampling, seed 17. No training predicates enter sampling.
Fresh serial runs for ours; baselines reuse the explicitly selected manuscript evidence. † denotes an earlier adapted implementation; its errors/timings cover its supported subset. CE/E2E coverage is shown separately. Historical timing cohorts and repetition counts differ, so small latency differences are not established speedups.
CE is median estimation latency; E2E is mean successful-query planning + execution through the shared optimizer and DuckDB. New ours runs use three CE calls and one E2E repetition with a 60-second execution timeout. State is serialized bytes, not resident RAM or an equal-budget comparison.
Ours preprocessing includes one full adapter build (no extra warmed build). Baseline preprocessing boundaries remain as recorded: BayesCard * excludes unknown published planner-metadata construction cost; some original model-build timings overlapped other setup. PRICE original rows are accuracy-only with cached PostgreSQL inputs. Unknown values are not zero.

## STATS-CEB

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.137 | 1.203 | 4.801 | 1.153 | 3.244 | 877.606 | 146/146 |
| FactorJoin | 5.192 | 168.509 | 6.158 | 5.544 | 1,003.222 | 963.671 | 146/146 |
| BayesCard† | 9.120 | 37.366 | 8.293 | 1.503 | 10.873 | 1,038.042 | 131/131 |
| DuckDB | 0.333 | — | — | 259.808 | 152,172.851 | 917.937 | 146/146 |
| DeepDB† | 43.201 | 437.267 | 104.956 | 12.227 | 509.805 | 1,108.992 | 54/52 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF† | 0.456 | 29.181 | 106.739 | 1,593,734.536 | 1,715,828.119 | 15.116 | 2/2 |
| PRICE | — | — | — | 4.982 | 425.371 | — | 146/— |
| Wander Join (XDB) | 105.644 | 4.244 | 140.547 | 1.028 | 1.576 | 3,200.565 | 146/146 |
| LpBound | 13.943 | 10.860 | — | 30.804 | 2,848.036 | 1,075.521 | 146/146 |

Coverage denominator: 146 queries. Means over different successful subsets are not directly comparable.

## IMDb 1%

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.091 | 0.205 | 1.650 | 1.058 | 1.834 | 8.288 | 70/70 |
| FactorJoin† | 1.734 | 10.536 | 0.701 | 14.319 | 860.068 | 23.368 | 70/70 |
| BayesCard† | 2.244 | 5.275 | 1.145 | 1.399 | 16.686 | 26.893 | 70/70 |
| DuckDB | 0.256 | — | — | 24.434 | 3,833.103 | 10.159 | 70/70 |
| DeepDB† | 13.710 | 46.940 | 3.885 | 1.692 | 59.372 | 81.935 | 70/70 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF† | 4.496 | 8.912 | 36.395 | 1.635 | 106.767 | 34.802 | 15/15 |
| PRICE† | 9.515 | 3.797 | 41.138 | 2.372 | 103.618 | 91.970 | 70/70 |
| Wander Join (XDB) | 101.027 | 3.860 | 57.625 | 1.072 | 3.556 | 1,375.440 | 70/70 |
| LpBound† | 11.539 | 0.934 | 0.274 | 8.010 | 12,728.067 | 105.281 | 70/70 |

Coverage denominator: 70 queries. Means over different successful subsets are not directly comparable.

## Full IMDb / JOB-light

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.092 | 7.043 | 30.295 | 1.128 | 705.600 | 1,086.934 | 70/70 |
| FactorJoin† | 1.666 | 300.195 | 0.715 | 41.185 | 2,446.550 | 812.406 | 70/69 |
| BayesCard | 2.192 | 221.348* | 22.211 | 1.289 | 4.837 | 1,135.139 | 70/70 |
| DuckDB | 0.234 | — | — | 183.742 | 123,422.336 | 1,087.566 | 70/70 |
| DeepDB (C++) | 1.341 | 393.797 | 48.782 | 1.241 | 5.161 | 1,159.546 | 70/70 |
| DeepDB (Python) | 4.028 | 294.551 | 37.798 | 1.201 | 5.164 | 1,175.916 | 70/70 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF | — | — | — | — | — | — | —/— |
| PRICE | — | — | — | 4.029 | 75.688 | — | 70/— |
| Wander Join (XDB) | 105.310 | 167.462 | 5,799.008 | 1.218 | 11,004.100 | 2,606.749 | 70/70 |
| LpBound† | 11.056 | 137.804 | 0.342 | 10.156 | 1,929.159 | 846.586 | 70/69 |

Coverage denominator: 70 queries. Means over different successful subsets are not directly comparable.

## Financial

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.038 | 0.357 | 2.015 | 1.015 | 1.267 | 7.045 | 106/106 |
| FactorJoin† | 1.615 | 23.004 | 2.443 | 1.658 | 174.494 | 12.334 | 106/106 |
| BayesCard† | 1.655 | 8.301 | 2.470 | 1.013 | 1.443 | 12.836 | 90/90 |
| DuckDB | 0.173 | — | — | 6.439 | 136.044 | 7.616 | 106/106 |
| DeepDB† | 6.621 | 64.645 | 12.649 | 1.016 | 1.592 | 23.831 | 90/90 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF | — | — | — | — | — | — | —/— |
| PRICE† | 9.439 | 1.021 | 41.191 | 1.369 | 4.758 | 29.442 | 106/106 |
| Wander Join (XDB) | 100.502 | 6.385 | 156.227 | 1.004 | 1.018 | 508.250 | 106/106 |
| LpBound† | 13.580 | 11.609 | 0.778 | 2.382 | 43.000 | 35.450 | 106/106 |

Coverage denominator: 106 queries. Means over different successful subsets are not directly comparable.

## TPC-H SF 0.01

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.042 | 0.112 | 1.061 | 1.005 | 1.025 | 1.069 | 53/53 |
| FactorJoin† | 0.859 | 0.403 | 0.397 | 1.637 | 4.587 | 2.585 | 53/51 |
| BayesCard† | 1.321 | 0.761 | 0.453 | 1.004 | 1.028 | 5.079 | 53/53 |
| DuckDB | 0.153 | — | — | 3.183 | 19.533 | 1.382 | 53/53 |
| DeepDB† | 1.617 | 4.268 | 1.809 | 1.003 | 1.026 | 4.430 | 53/53 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF | — | — | — | — | — | — | —/— |
| PRICE† | 9.427 | 7.157 | 41.125 | 1.300 | 1.534 | 16.641 | 53/53 |
| Wander Join (XDB) | 100.392 | 4.466 | 9.266 | 1.004 | 1.015 | 398.797 | 53/53 |
| LpBound† | 9.221 | 0.952 | 0.258 | 3.146 | 5.981 | 15.986 | 53/53 |

Coverage denominator: 53 queries. Means over different successful subsets are not directly comparable.

## TPC-H SF 0.1

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.055 | 0.386 | 3.022 | 1.012 | 1.056 | 6.446 | 53/53 |
| FactorJoin† | 0.809 | 2.553 | 0.283 | 1.583 | 4.660 | 8.261 | 53/51 |
| BayesCard† | 2.288 | 4.390 | 0.659 | 1.003 | 1.018 | 11.718 | 53/53 |
| DuckDB | 0.156 | — | — | 3.643 | 25.685 | 6.862 | 53/53 |
| DeepDB† | 1.627 | 5.064 | 6.234 | 1.003 | 1.009 | 10.129 | 53/53 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF | — | — | — | — | — | — | —/— |
| PRICE† | 9.649 | 0.720 | 41.123 | 1.277 | 1.460 | 24.883 | 53/53 |
| Wander Join (XDB) | 100.570 | 4.803 | 89.445 | 1.006 | 1.021 | 404.404 | 53/53 |
| LpBound† | 9.406 | 6.109 | 0.298 | 3.169 | 5.768 | 21.789 | 53/53 |

Coverage denominator: 53 queries. Means over different successful subsets are not directly comparable.

## TPC-DS SF 1

| Method | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ours (block-only) | 0.055 | 4.254 | 6.074 | 1.014 | 1.054 | 24.782 | 120/120 |
| FactorJoin† | 2.887 | 376.839 | 13.061 | 2.081 | 26.628 | 34.913 | 120/120 |
| BayesCard† | 2.252 | 67.755 | 9.678 | 1.021 | 1.130 | 29.584 | 120/120 |
| DuckDB | 0.139 | — | — | 8.746 | 58.013 | 25.468 | 120/120 |
| DeepDB† | 6.764 | 180.457 | 127.692 | 1.017 | 1.077 | 42.959 | 120/120 |
| FLAT | — | — | — | — | — | — | —/— |
| SumRDF | — | — | — | — | — | — | —/— |
| PRICE† | 8.732 | 5.247 | 41.216 | 1.400 | 33.385 | 45.531 | 120/120 |
| Wander Join (XDB) | 100.852 | 33.541 | 1,039.328 | 1.011 | 1.056 | 427.176 | 120/120 |
| LpBound† | 12.223 | 235.412 | 2.804 | 3.276 | 20.281 | 48.004 | 120/120 |

Coverage denominator: 120 queries. Means over different successful subsets are not directly comparable.

