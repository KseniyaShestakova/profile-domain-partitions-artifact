# Fixed-memory sampling experiments

Run with the existing environment:

```sh
PYTHONPYCACHEPREFIX=/tmp/cardest_pycache multidataset_study/bc-env/bin/python sampling_study/run.py
```

Optional positional arguments select datasets: `imdb_full stats imdb_1pct
tpch_0.1 tpch_0.01 financial tpcds`. The runner reuses already downloaded/generated
data, fixed workloads, exact answers and fitted partitions. TPC-H SF .01 had no
saved adjusted-spectral maps, so these are generated with the same existing
algorithm/settings and saved separately here. No query answers choose partitions.

## Protocol

- Fixed 64 blocks per domain (capped by domain size), with frequency,
  degree-preserved spectral, and degree-preserved spectral plus heavy singletons.
- Exactly the same retained row budget and columns per table across sampling
  strategies: up to 8,192 rows/table for all datasets; also 32,768 for full IMDb.
- Six seeds: 17/29/43/59/71/89. Small tables are retained in full.
- The original weighted block estimator and inverse-inclusion weights are used.
  Partitions are not refit for any sampler. Uniform samples reproduce preceding
  saved estimates and byte counts wherever matching runs exist.
- Every within-dataset/budget comparison asserts identical fixed-width payload,
  including raw retained columns, weights, block IDs, domain keys, assignments
  and sizes. No strata counts, signatures or training predicate metadata are
  needed by inference. Saved training descriptions are experiment artifacts.
  Temporary preprocessing memory/Python object overhead are not measured.

Source scopes remain those of the preceding studies: full local STATS/146 queries;
full six-table IMDb/JOB-light/70 queries; IMDb 1%/70; custom CQs on TPC-H SF .01
and .1/53 each; original Financial/Berka/106 custom CQs; eight selected TPC-DS
SF1 tables/120 custom CQs. These are not the full JOB or official TPC workloads.

## Sampling algorithms

1. **Uniform:** simple random sampling without replacement, weight N/B.
2. **Block:** stratify by the tuple of join-block labels for a table.
3. **Block + attribute:** also stratify by one data-selected non-join attribute.
   Choose the attribute with the largest distinct count between 2 and 256;
   preserve its exact values. If none qualifies, use eight quantile bins of the
   highest-cardinality non-join attribute. NULL is a separate category. This
   selection uses no queries, thresholds or answer counts. It does not preserve
   every rare value of high-cardinality attributes such as IMDb keyword_id.
4. **Workload + block:** stratify by join blocks and the truth-value signature of
   local filter conjunctions from even-indexed queries. Use at most the first 24
   distinct conjunctions per table, selected in workload order without looking
   at cardinalities. Odd-indexed queries are held out from this construction.
   Exact query answers never enter the sampler.

Every nonempty stratum gets at least one retained row. Remaining slots are
allocated in proportion to square root of stratum population, with population
caps and deterministic remainder handling. Rows are sampled uniformly without
replacement within each stratum; the retained weight is population/sample count.
Weights sum to the table population exactly up to floating-point tolerance. Thus
each filtered table count is design-unbiased; this does not make a smoothed join
estimate unbiased or guarantee low q-error.

If a stratum cross-product is too large, coarsen ONLY the sampling block labels
until there are at most B/2 strata. Estimator partitions remain unchanged. A
bounded modulo merge of context groups is a final fallback if contexts alone
exceed the limit. Actual coarsening and stratum counts are recorded per table.
This controls budget exactly but can weaken join-support preservation.

The samplers reserve representation for blocks, not coordinated inclusion of
individual join keys across tables. They do not guarantee arbitrary exact-key
joins will have matching sampled keys. Independent sampling remains per table.

## Full IMDb results

At 8,192 rows/table, all methods retain **30.372 MiB**. Results pool 420 query/seed
cases per row. Lower median/p95 q-error is better.

| Partition | Sampling | Median | p95 | False-zero cases |
|---|---|---:|---:|---:|
| Frequency | Uniform | 1.5821 | 1224.0000 | 55 |
| Frequency | Block | 1.5240 | 1224.0000 | 45 |
| Frequency | Block + attribute | 1.4194 | 1224.0000 | 28 |
| Frequency | Workload + block | 1.4389 | 14.7557 | 0 |
| Spectral + degrees | Uniform | 1.3175 | 1224.0000 | 56 |
| Spectral + degrees | Block | 1.2476 | 1224.0000 | 46 |
| Spectral + degrees | Block + attribute | 1.2369 | 1224.0000 | 24 |
| Spectral + degrees | Workload + block | 1.1064 | 2.0337 | 0 |
| Spectral + degrees + heavy | Uniform | 1.3288 | 1224.0000 | 56 |
| Spectral + degrees + heavy | Block | 1.1829 | 1224.0000 | 43 |
| Spectral + degrees + heavy | Block + attribute | 1.1702 | 933.1727 | 24 |
| Spectral + degrees + heavy | Workload + block | 1.1066 | 2.4854 | 0 |

At 32,768 rows/table, all retain **34.685 MiB**. Degree-preserved spectral with
uniform sampling is 1.1947/195.4026, versus 1.1033/2.0337 for workload + block;
false zeros fall from 34 to zero. With frequency partitions, uniform is
1.5728/72.0000 versus 1.4389/14.7557 for workload + block. Block-only stratification
is not consistently better than uniform; some runs have worse p95 or more zeros.

### Workload-awareness and held-out interpretation

These improvements are workload-dependent, not a query-agnostic guarantee.
Predicate signatures preserve filter distinctions that a uniform sample misses.
When an evaluated filter is a union of preserved strata, its weighted count can
be exact, explaining results close to the full-data block estimator.

For full IMDb, 35 queries are held out, but 20 of them reuse only local
conjunctions already present in training. Fifteen contain a new conjunction.
For degree-preserved spectral at the smaller budget:

| Evaluation subset | Uniform median / p95 | Workload + block median / p95 |
|---|---:|---:|
| All 35 held-out queries, six seeds | 1.2862 / 1224.0000 | 1.1281 / 2.0337 |
| 15 held-out queries with a new conjunction, six seeds | 1.1856 / 290.8909 | 1.1002 / 1.9452 |

New conjunctions may still reuse individual predicates or be determined by
training predicate signatures. This is not a held-out-template or wholly unseen
predicate-value test. The train/test split was fixed by query parity; no tuning
on these held-out answers was performed. It is a preliminary workload-aware
result, not a claim of arbitrary-query generalization.

## Previous datasets: p95 comparison

All rows below use 8,192 rows/table and exactly matched payload within dataset.
The complete reports also include medians, every partition and held-out results.

| Dataset | Partition | Uniform | Block | Block + attribute | Workload + block |
|---|---|---:|---:|---:|---:|
| STATS | Frequency | 27.1635 | 12.2614 | 10.7385 | 10.1611 |
| STATS | Spectral + degrees | 9.1707 | 9.4613 | 11.3918 | 12.5423 |
| STATS | Spectral + degrees + heavy | 9.5617 | 6.0455 | 6.3374 | 6.4191 |
| IMDb 1% | Frequency | 4.8833 | 8.8022 | 3.9579 | 8.5492 |
| IMDb 1% | Spectral + degrees | 3.9355 | 3.6906 | 2.2916 | 3.0703 |
| TPC-H .1 | Frequency | 1.0398 | 1.0403 | 1.0189 | 1.0138 |
| TPC-H .1 | Spectral + degrees | 1.0405 | 1.0370 | 1.0178 | 1.0188 |
| TPC-H .01 | Frequency | 1.0243 | 1.0266 | 1.0202 | 1.0202 |
| TPC-H .01 | Spectral + degrees | 1.0231 | 1.0210 | 1.0226 | 1.0198 |
| Financial | Frequency | 1.5664 | 1.5664 | 1.5664 | 1.5664 |
| Financial | Spectral + degrees | 1.2206 | 1.2638 | 1.2796 | 1.2482 |
| TPC-DS SF1 | Frequency | 1.4561 | 1.3826 | 1.2425 | 1.2414 |
| TPC-DS SF1 | Spectral + degrees | 1.3817 | 1.0949 | 1.1299 | 1.0387 |

There is no universal best sampler. STATS degree-preserved spectral gets worse
with stratification, especially on held-out queries: workload + block held-out
p95 is 59.3122 versus uniform's 10.9767. STATS degree+heavy instead benefits from
plain block stratification, with held-out p95 17.7033 -> 5.6279. Smaller strata
and unequal weights can increase variance for predicates not well aligned with
the strata. Financial largely retains its prior partition-error limitation
because seven tables are already stored in full. TPC-DS benefits strongly from
filter-aware stratification even though multiple joined tables are sampled.

## Cost, checks and artifacts

Stratification adds preprocessing: full-row block assignment, context discovery
or predicate scans, sorting/grouping and budget allocation. For full IMDb,
grouping/allocation alone takes roughly 5.5–6.3 seconds per configuration; draws
take milliseconds to tens of milliseconds. These exclude context construction
and full-row block assignment. The implementation computes all contexts jointly
and assigns blocks to full tables even for the uniform control, so these are
diagnostic component timings, not fair standalone end-to-end sampler timings.
Uniform can map only retained rows in a production implementation. Partition
construction times are not repeated or charged here; fitted partitions are reused.

All **49,536 predictions** completed. All **288 independent weighted SQL checks**,
same-payload assertions, weight-total assertions and available uniform-baseline
reproduction checks passed. One hundred randomized allocation checks passed;
a 2,000-draw toy check of weighted filtered counts agrees with its exact target
within sampling error. Counts and query-overlap audits are in `validation.json`.

Each `<dataset>.json` stores predictions, sampler plans and component timings;
`<dataset>_summary.json` includes per-seed and novel-conjunction holdout metrics;
`<dataset>_report.txt` gives readable comparisons. No zeros or difficult queries
are dropped. No existing C++ estimator or default sampler is changed.

Recommendation: workload + block stratification is a strong candidate for a
stable JOB-light workload with degree-preserved spectral partitions. For unknown
filters, block + attribute reduces misses but does not solve rare-filter sampling
on full IMDb. Keep strategy choice configurable; do not transfer the IMDb winner
unchanged to STATS or Financial.
