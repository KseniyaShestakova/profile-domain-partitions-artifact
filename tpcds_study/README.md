# TPC-DS SF 1 partition comparison

## Reproduction

The complete SF1 DuckDB database and official extension are already in `data/`.
Use the existing environment:

```sh
multidataset_study/bc-env/bin/python tpcds_study/run.py
```

For a fresh generation, first download the official extension matching DuckDB
1.4.5/osx_arm64 from the URL in `data_manifest.json`, placing its gzip file in
`data/`. Then run `tpcds_study/generate.py` before the experiment. The generator
refuses to overwrite an existing database. It calls `dsdgen(sf=1)` with one thread
and a 6 GB DuckDB memory limit. The original generation took 7.553 seconds and
created all 24 tables; the resulting database is approximately 315 MiB on disk.
This generator time is separate from estimator preprocessing.

## Workload and source data

This is **a custom conjunctive cardinality-estimation workload on TPC-DS data**,
not the official TPC-DS query suite or a TPC benchmark performance result.
The scale factor is 1. No source rows are downsampled.

The workload uses eight tables and 5,520,264 rows:

| Table | Rows |
|---|---:|
| store_sales | 2,880,404 |
| catalog_sales | 1,441,548 |
| web_sales | 719,384 |
| store_returns | 287,867 |
| customer | 100,000 |
| date_dim | 73,049 |
| item | 18,000 |
| store | 12 |

The other generated tables are not part of this evaluation. A fixed set of 6–8
columns per table is projected before feature construction, retaining all tested
join/filter columns plus additional profile attributes. Exact columns and all
24 source table counts are recorded in `data_manifest.json`. All methods use
the same projection. These timings do not cover profiles for all columns of all
24 TPC-DS tables.

There are 120 unique queries: 15 templates times eight parameter settings. Each
sales channel has item-, date- and customer-join templates. Additional templates
cover store joins and three-table item/date, customer/date and customer/store
joins, including returns. Filters cover category, year, birth year, quantities,
price, profit, employee count and current item price. Thresholds are fixed in
`run.py`, not chosen from observed cardinalities. All answers are positive,
ranging from 1,034 to 1,610,249 rows.

Queries have two or three tables and at most two join-variable groups, matching
the existing evaluator. They do not cover arbitrary TPC-DS SQL, outer joins,
correlated subqueries, aggregation outputs, cyclic patterns or higher-arity joins.
`workload.json` is written before truth computation. Fitting sees source data,
not query answers or thresholds; no test-answer-based partition selection occurs.
Categorical values are dictionary encoded identically for all methods, with
dictionaries recorded in the manifest and encoded SQL checked against raw SQL.

## Methods and memory

The experiment reuses the Financial harness and unchanged spectral-adjustment
implementations: frequency; 16-component spectral; 32-component spectral;
per-relation degrees appended after SVD; K/4 heavy-key singleton blocks; and
degrees plus heavy-key singletons. Heavy blocks consume the existing total
budget. K=32/64 per join domain; the store domain has only 12 keys and is exact.

Every method uses identical uniform samples and weights for seeds 17/29/43/59/71/89:
8,192 rows from each of seven tables plus all 12 store rows, or 57,356 retained
rows. This tests joins where multiple participating tables are sampled. Full-data
estimates are evaluated separately. Synopsis payload includes all retained
projected columns, weights, block IDs, key maps and block sizes. Equality is
asserted for every budget/seed across methods. Embeddings and profiles are
temporary preprocessing data, not persistent synopsis storage. Constant encoding
metadata, Python objects and peak memory are excluded and not benchmarked.

## Timing and verification

Partition build time includes the required key statistics, profile generation,
SVD and clustering. Frequency is charged only its key/degree statistics and
grouping. Shared stages are charged to each method for its standalone estimate.
Sample/assignment time, common load/encoding and query-answer computation are
recorded separately. These are single-run, single-numerical-thread component
measurements, not repeated isolated end-to-end timings. The script imports the
shared harness rather than maintaining a separate copy of estimation code.

Every exact query answer is checked three ways: raw SQL, grouped bag-semantics
SQL, and encoded SQL. Representative full-data block estimates are independently
checked with DuckDB. `results.json` contains every estimate and component time;
`summary.json` contains per-seed and aggregate metrics; `report.txt` contains
sampled/full-data comparisons; `partitions.npz` contains key maps. Q-error floors
truth and estimate at one, including any estimated zeros. Query parameters and
sample seeds are correlated and are not independent significance-test samples.

## Results

All 10,080 estimates completed with no false-zero predictions. All 240 raw/
grouped/encoded answer comparisons and 132 independent block-estimate SQL checks
passed, as did every matched-payload assertion.

| Method | K=32 sampled median / p95 | K=64 sampled median / p95 | Build seconds K=32 / K=64 |
|---|---:|---:|---:|
| Frequency | 1.0439 / 2.1188 | 1.0315 / 1.4561 | 2.148 / 2.146 |
| Original spectral | 1.0345 / 1.3805 | 1.0365 / 1.3809 | 8.361 / 8.376 |
| Spectral, 32 components | 1.0349 / 1.4421 | 1.0358 / 1.4035 | 8.872 / 9.121 |
| Spectral + degrees | 1.0353 / 1.3820 | 1.0350 / 1.3817 | 8.362 / 8.444 |
| Spectral + heavy singletons | 1.0330 / 1.4137 | 1.0357 / 1.3854 | 8.330 / 8.326 |
| Spectral + degrees + heavy | 1.0360 / 1.3860 | 1.0339 / 1.4019 | 8.340 / 8.364 |

Persistent payload is exactly 6,521,388 bytes at K=32 and 6,522,156 at K=64,
respectively 6.219 and 6.220 MiB, for every method. Sampling plus block assignment
adds approximately 0.017 seconds. Common loading/projecting/encoding takes
0.947 seconds. Thus preprocessing including loading but excluding data generation
is approximately 3.11 seconds for frequency and 9.34 seconds for original spectral
at K=64. Single-run times are approximate and do not measure peak RSS.

Original spectral has the lowest pooled p95 at both budgets. At K=32 it improves
both pooled median and p95 over frequency and its p95 is better on every sample
seed. At K=64 frequency has the better median; original spectral's p95 improves
on four of six seeds but worsens on seeds 29 and 89. Adjustments do not provide a
consistent advantage over original spectral on the sampled workload. The 32-rank
variant costs more and has worse p95; degree preservation has very similar p95.

Full-data median/p95 for frequency vs original spectral:

| Blocks | Frequency | Original spectral |
|---|---:|---:|
| 32 | 1.0063 / 1.6901 | 1.0028 / 1.0377 |
| 64 | 1.0061 / 1.2358 | 1.0022 / 1.0277 |

The full-data improvement is much larger than the sampled improvement. At K=32,
degree preservation further improves full-data p95 to 1.0254, but does not improve
sampled p95. These observations suggest that sampling accounts for much of the
remaining error with spectral partitions; they do not prove all residual error
is sampling variance. A larger or different sampling design would be a separate
experiment, requiring a new memory-budget comparison.

Conclusion: for this custom SF1 workload, original spectral is the best tested
spectral default for tail accuracy, particularly at 32 blocks. Frequency remains
about four times cheaper to build and is competitive at 64 blocks. The degree
and heavy-key modifications that helped other datasets do not reliably improve
the sampled TPC-DS estimates. This is not a universal ranking or a result for
the complete official TPC-DS query suite.
