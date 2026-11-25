# Serial V-optimal (F,F) with conditional counts

Fresh, serial measurements under the shared machine lock. K <= 64, 8192 fallback rows/table, seed 17, historical CC byte caps; one native build, three CE calls after warmup, three executions per query with 60-second caps. Preprocessing is the first native construction. Full adapter construction and phase timings are retained in baseline_summary.json. This is a new timing cohort; do not infer cross-cohort speed-ups.

| Dataset | CE/E2E | CE median ms | Prep s | MiB | Mean q | Median q | P95 q | E2E mean ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| STATS-CEB | 146/146 | 0.121 | 0.088 | 3.559 | 2.583 | 1.266 | 3.953 | 859.421 |
| IMDb 1% | 70/70 | 0.012 | 0.035 | 1.629 | 2.163 | 1.168 | 2.577 | 7.290 |
| Full IMDb | 70/70 | 0.012 | 2.142 | 30.167 | 1.827 | 1.174 | 2.007 | 1072.156 |
| Financial | 106/106 | 0.041 | 0.034 | 1.944 | 5.840 | 1.025 | 1.560 | 6.855 |
| TPC-H .01 | 53/53 | 0.036 | 0.008 | 0.954 | 1.008 | 1.006 | 1.023 | 0.915 |
| TPC-H .1 | 53/53 | 0.068 | 0.048 | 2.326 | 1.012 | 1.008 | 1.039 | 6.568 |
| TPC-DS 1 | 120/120 | 0.037 | 0.393 | 4.486 | 1.025 | 1.012 | 1.072 | 24.435 |

Each fresh state is byte-identical to the independently SQL-validated conditional-count state from the preceding partition campaign. Every fresh prediction and atom-coverage count matches its independent hybrid-factor reference. See validation.json for hashes and provenance.

The PDF supplement preserves the original manuscript pages. The original clean PDF remains in output/pdf/profile_partitions_clean.before_serial_voptimal_20261124.pdf. The server reproduction manifest continues to describe that original frozen paper; it is not silently refrozen.
