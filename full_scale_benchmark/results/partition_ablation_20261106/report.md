# Native C++ partition ablation

CE: median query latency (three timed calls); preprocessing: one full adapter build; state: serialized synopsis; E2E: mean planning + execution on successful queries.
Budget: up to 64 blocks/domain and 8192 sampled rows/table; seed 17; workload-block sampling. Actual rows can change with partitions. One E2E execution/query. See the paper protocol for limitations.

## STATS-CEB

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.110 | 0.334 | 4.801 | 1.499 | 8.813 | 867.494 |
| Plain spectral | 0.111 | 1.253 | 4.801 | 1.185 | 2.740 | 858.981 |
| Degree-preserving | 0.117 | 1.303 | 4.801 | 1.144 | 5.077 | 848.381 |
| Heavy-key-protected | 0.112 | 1.238 | 4.801 | 1.097 | 3.798 | 855.227 |
| Higher-rank (32) | 0.110 | 1.363 | 4.801 | 1.175 | 2.333 | 854.932 |

Successful E2E coverage: Frequency 146/146; Plain spectral 146/146; Degree-preserving 146/146; Heavy-key-protected 146/146; Higher-rank (32) 146/146

## IMDb 1\%

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.075 | 0.111 | 1.650 | 1.199 | 6.108 | 7.979 |
| Plain spectral | 0.077 | 0.192 | 1.650 | 1.085 | 2.986 | 7.810 |
| Degree-preserving | 0.081 | 0.212 | 1.650 | 1.036 | 2.781 | 7.910 |
| Heavy-key-protected | 0.081 | 0.189 | 1.650 | 1.064 | 1.921 | 7.877 |
| Higher-rank (32) | 0.077 | 0.231 | 1.650 | 1.100 | 2.824 | 7.778 |

Successful E2E coverage: Frequency 70/70; Plain spectral 70/70; Degree-preserving 70/70; Heavy-key-protected 70/70; Higher-rank (32) 70/70

## Full IMDb / JOB-light

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.077 | 3.507 | 30.295 | 1.452 | 12.730 | 1112.279 |
| Plain spectral | 0.077 | 7.187 | 30.295 | 1.135 | 2.272 | 1060.796 |
| Degree-preserving | 0.077 | 7.334 | 30.295 | 1.072 | 1.826 | 1063.542 |
| Heavy-key-protected | 0.079 | 7.377 | 30.295 | 1.136 | 2.934 | 1083.591 |
| Higher-rank (32) | 0.076 | 7.602 | 30.295 | 1.120 | 2.145 | 1091.404 |

Successful E2E coverage: Frequency 70/70; Plain spectral 70/70; Degree-preserving 70/70; Heavy-key-protected 70/70; Higher-rank (32) 70/70

## Financial

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.032 | 0.468 | 2.015 | 1.022 | 1.564 | 7.064 |
| Plain spectral | 0.032 | 0.390 | 2.015 | 1.021 | 1.472 | 6.787 |
| Degree-preserving | 0.032 | 0.389 | 2.015 | 1.007 | 1.256 | 6.657 |
| Heavy-key-protected | 0.032 | 0.391 | 2.015 | 1.012 | 1.378 | 6.695 |
| Higher-rank (32) | 0.032 | 0.425 | 2.015 | 1.025 | 1.480 | 6.674 |

Successful E2E coverage: Frequency 106/106; Plain spectral 106/106; Degree-preserving 106/106; Heavy-key-protected 106/106; Higher-rank (32) 106/106

## TPC-H SF 0.01

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.029 | 0.059 | 1.061 | 1.004 | 1.014 | 0.892 |
| Plain spectral | 0.030 | 0.107 | 1.061 | 1.003 | 1.023 | 0.917 |
| Degree-preserving | 0.029 | 0.110 | 1.061 | 1.006 | 1.023 | 0.904 |
| Heavy-key-protected | 0.034 | 0.101 | 1.061 | 1.004 | 1.018 | 0.884 |
| Higher-rank (32) | 0.032 | 0.130 | 1.061 | 1.005 | 1.030 | 0.894 |

Successful E2E coverage: Frequency 53/53; Plain spectral 53/53; Degree-preserving 53/53; Heavy-key-protected 53/53; Higher-rank (32) 53/53

## TPC-H SF 0.1

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.034 | 0.171 | 3.022 | 1.002 | 1.012 | 6.032 |
| Plain spectral | 0.040 | 0.390 | 3.022 | 1.008 | 1.032 | 6.146 |
| Degree-preserving | 0.044 | 0.401 | 3.022 | 1.007 | 1.021 | 6.310 |
| Heavy-key-protected | 0.042 | 0.380 | 3.022 | 1.003 | 1.010 | 6.111 |
| Higher-rank (32) | 0.040 | 0.466 | 3.022 | 1.003 | 1.011 | 6.282 |

Successful E2E coverage: Frequency 53/53; Plain spectral 53/53; Degree-preserving 53/53; Heavy-key-protected 53/53; Higher-rank (32) 53/53

## TPC-DS SF 1

| Strategy | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms |
|---|---:|---:|---:|---:|---:|---:|
| Frequency | 0.039 | 1.147 | 6.074 | 1.009 | 1.239 | 24.246 |
| Plain spectral | 0.035 | 4.604 | 6.074 | 1.006 | 1.038 | 24.784 |
| Degree-preserving | 0.035 | 4.561 | 6.074 | 1.004 | 1.040 | 24.549 |
| Heavy-key-protected | 0.038 | 4.581 | 6.074 | 1.005 | 1.047 | 24.619 |
| Higher-rank (32) | 0.037 | 4.697 | 6.074 | 1.004 | 1.047 | 24.589 |

Successful E2E coverage: Frequency 120/120; Plain spectral 120/120; Degree-preserving 120/120; Heavy-key-protected 120/120; Higher-rank (32) 120/120

