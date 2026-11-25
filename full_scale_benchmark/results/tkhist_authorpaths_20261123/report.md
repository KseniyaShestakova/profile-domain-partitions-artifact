# TKHist comparison

Author operators at db211d21b252d163cabeb8aea65cb3380969a093. Supplied-schema transport; more than two domains / ambiguous bridges unsupported. Matched accuracy subsets; new TKHist timing cohort. See full_scale_benchmark/TKHIST.md and validation.json.

| Dataset | CE | E2E | TKHist q50/q95 | CC matched q50/q95 |
|---|---:|---:|---:|---:|
| stats | 146/146 | 146 | 2.071/22.729 | 1.153/3.244 |
| imdb_1pct | 70/70 | 70 | 1.717/72.296 | 1.032/1.716 |
| imdb_full | 70/70 | 70 | 2.324/24.656 | 1.072/1.826 |
| financial | 106/106 | 106 | 1.227/3.321 | 1.015/1.267 |
| tpch_0.01 | 53/53 | 53 | 1.017/1.130 | 1.005/1.025 |
| tpch_0.1 | 53/53 | 53 | 1.004/1.023 | 1.010/1.056 |
| tpcds | 104/120 | 104 | 37.832/41.007 | 1.015/1.055 |

On full IMDb, TKHist gives P50/P95 q-errors 2.324/24.656, compared with 1.128/705.600 for Block, 1.072/1.826 for WA, and 1.072/1.826 for CC. The tail favors TKHist over Block, and WA/CC over TKHist. Storage and predicate metadata differ across these configurations. On TPC-H 0.1, TKHist gives 1.004/1.023, versus 1.010/1.056 for CC.

TPC-DS completes 104/120 queries. The original fitting code fails for the store-key histograms of store sales and store returns: its arrays have lengths 199 and 120. The 16 affected queries remain failures. The other six configurations have full CE and E2E coverage. The matched accuracy table therefore uses 104 queries on TPC-DS and the complete workloads elsewhere.
