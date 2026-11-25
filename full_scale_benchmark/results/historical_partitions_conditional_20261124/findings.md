# Conditional-count partition comparison: findings

Every strategy was rebuilt using the same conditional-count policy and per-dataset cap. All 84 runs completed; all 7 416 estimates and all deployed summaries passed independent checks.

| Dataset | Ours mean q | Ours median q | Ours P95 q | Lowest-P95 variant | Lowest P95 q |
|---|---:|---:|---:|---|---:|
| stats | 1,742 | 1,153 | 3,244 | Ours: degree-preserving spectral | 3,244 |
| imdb_1pct | 1,152 | 1,032 | 1,716 | Ours: degree-preserving spectral | 1,716 |
| imdb_full | 1,708 | 1,072 | 1,826 | Ours: degree-preserving spectral | 1,826 |
| financial | 1,062 | 1,015 | 1,267 | Ours: degree-preserving spectral | 1,267 |
| tpch_0.01 | 1,009 | 1,005 | 1,025 | SumRDF typed degrees (adaptation) | 1,023 |
| tpch_0.1 | 1,016 | 1,010 | 1,056 | Ours: frequency + heavy keys | 1,021 |
| tpcds | 1,019 | 1,014 | 1,054 | Ours: degree-preserving spectral | 1,054 |

Our degree-preserving spectral variant has the lowest P95 on 5 of seven datasets. This is a descriptive ranking for this seed and budget; it is not a statistical significance claim.

Full IMDb returns to the earlier CC accuracy: mean 1,708, median 1,072, P95 1,826. Its 254/254 local atom occurrences use exact summaries, and it has 0 false zeros. The prior uniform-sample diagnostic had mean 21862,128 and 10 false zeros. Eleven of the 12 CC variants have zero false zeros on full IMDb. Compressed has one: its company summary is marginal-only under the byte cap, so the company_id = 22956 filter falls back to a sample that misses it. Query index 58 has truth 191 935 and estimate zero; this raises its mean q-error to 2743,807 despite median 1,211.

Elsewhere, the schema, predicates and cap can leave some local factors on fallback samples. CC does not eliminate the within-block join approximation. The cost/coverage tables expose these differences; compare the complete deployment policy, rather than attributing every change solely to partition geometry.

The [full report](report.md) and [CSV](comparison.csv) contain all accuracy, CE latency, partition/CC/full-build times, synopsis sizes, caps, group counts, supported atoms and false-zero counts.
