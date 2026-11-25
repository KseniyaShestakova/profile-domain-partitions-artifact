# Common mapping compaction, 2026-11-17

Sizes include the packed synopsis and counts sidecar; no benchmark timing was rerun. Historical CC allocation caps remain unchanged.

| Dataset | Old Block MiB | Old WA MiB | Old CC MiB | Compact Block MiB | Compact WA MiB | Compact CC MiB |
|---|---:|---:|---:|---:|---:|---:|
| STATS-CEB | 4.801 | 4.801 | 3.547 | 3.476 | 3.465 | 3.547 |
| IMDb 1% | 1.650 | 1.650 | 1.572 | 1.425 | 1.426 | 1.572 |
| Full IMDb / JOB-light | 30.295 | 30.295 | 24.809 | 1.733 | 1.737 | 24.456 |
| Financial | 2.015 | 2.015 | 1.944 | 1.861 | 1.861 | 1.944 |
| TPC-H SF 0.01 | 1.061 | 1.061 | 0.954 | 0.952 | 0.952 | 0.954 |
| TPC-H SF 0.1 | 3.022 | 3.022 | 2.311 | 1.349 | 1.346 | 2.311 |
| TPC-DS SF 1 | 6.074 | 6.074 | 4.486 | 4.189 | 4.182 | 4.486 |

Validation: 1,854 full-query checks; 13,956 distinct connected-subquery checks; estimates bit-identical. Samples, populations, weights, masks, normalizers and logical count fields preserved.

C++ conversion tool: `cardest_compact`; reusable API: `compact_sample_mappings`. Detailed byte counts, source hashes, conversion times and validation counts are in comparison.json and per-state evidence.json.
