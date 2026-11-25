# Financial/Berka partition experiment

Reproduce using the existing environment:

```sh
multidataset_study/bc-env/bin/python financial_study/run.py
```

## Data and provenance

Source: https://github.com/jlacko/berka-dataset (public mirror of original
PKDD'99 Financial/Berka files). The downloaded archive, original ASC files and
CTU source page are in `data/`. Per-file SHA256 and row counts are recorded in
`data_manifest.json`. Archive SHA256:
`41b54b916533bc269c8d56da9306cec0f1cc40f2c8f5d96c216872e4296531fb`.

This is the original eight-table representation, not an export of CTU's modified
Financial database. In particular, the original birth_number field is retained
rather than split into birth date and gender. It contains 1,079,680 rows:

| Table | Rows |
|---|---:|
| account | 4,500 |
| card | 892 |
| client | 5,369 |
| disp | 5,369 |
| district | 77 |
| loan | 682 |
| orders (source order.asc) | 6,471 |
| trans | 1,056,320 |

No source rows are downsampled. Strings are dictionary encoded for estimation;
missing values remain NaN. Encoding dictionaries are saved in the manifest.
Original numeric YYMMDD dates are retained; card.issued is converted to its
numeric YYMMDD part. Query categorical equality is translated using the same
dictionary, and every encoded SQL answer is checked against raw SQL.

## Fixed workload

Ten templates span account/transaction, account/loan, transaction/loan,
transaction/order, account/disposition/client, district/client/disposition,
card/disposition/client, district/account/transaction, account/transaction/loan,
and account/disposition/card joins. Filters use dates, amounts, balances, loan
duration/status, card type, disposition type, birth_number and district income.

Twelve fixed parameter combinations per template initially produce 120 SQL
statements, reduced to **106 unique queries** by exact SQL deduplication. Five
have zero results and remain in the workload. Numeric thresholds and categorical
values are declared in the script; no selectivity targets or true answers guide
generation, partition fitting or parameter selection. `workload.json` is written
before truth computation. `queries.json` includes encoded SQL and exact answers.

These are custom exploratory queries, not an established Financial cardinality
benchmark. They cover two-/three-table equijoins with at most two join-variable
groups; no selfjoins, cyclic patterns or higher-arity query stress test. Query
variants share templates and are not statistically independent observations.

## Methods, fixed memory and samples

Methods are imported unchanged from `partition_search/spectral_adjustments.py`:
frequency; original 16-component SVD/profile clustering; 32-component SVD;
raw per-relation degrees appended after SVD; K/4 heavy-key singleton blocks;
and degree preservation plus heavy singletons. All cluster settings and weights
are the same as in the preceding STATS/IMDb/TPC-H experiment.

Use 32 and 64 blocks per join domain. Singleton reservations consume the same
total budget. Only one map collection is retained per evaluated configuration.
Profiles, embeddings and candidate-map artifacts are not part of the deployed
synopsis. The estimator is unchanged.

Use the same uniformly selected row indices and inverse-probability weights for
every method, seeds 17/29/43/59/71/89, up to 8,192 rows per table. Only trans exceeds
that cap: seven tables are retained in full, plus 8,192 sampled transactions,
for 31,552 retained rows. Full-data configurations are evaluated separately.

Persistent fixed-width payload includes all retained encoded columns, sampled
block IDs, weights, key-to-block maps and block sizes. At K=32 it is about 2.034
MiB; at K=64 it is exactly 2,134,104 bytes (2.035 MiB). Equality across methods is
asserted for every budget/seed. Constant schema/encoding metadata, Python-object
overhead and peak preprocessing workspace are excluded. Dictionary metadata is
identical for all methods. Source and fitted profiles are not retained for inference.

## Results

Q-error floors truth and estimate at one; lower is better. Sampled metrics pool
106 queries times six seeds. All source rows are used for preprocessing.

| Method | K=32 median / p95 | K=64 median / p95 | Build seconds K=32 / K=64 |
|---|---:|---:|---:|
| Frequency | 1.0262 / 1.5922 | 1.0269 / 1.5664 | 0.111 / 0.111 |
| Original spectral | 1.0175 / 1.6347 | 1.0177 / 1.4486 | 0.519 / 0.568 |
| Spectral, 32 components | 1.0249 / 1.6193 | 1.0135 / 1.4679 | 0.558 / 0.650 |
| Spectral + degrees | 1.0154 / 1.2589 | 1.0146 / 1.2206 | 0.495 / 0.553 |
| Spectral + heavy singletons | 1.0174 / 1.5974 | 1.0165 / 1.5929 | 0.479 / 0.529 |
| Spectral + degrees + heavy | 1.0147 / 1.3262 | 1.0122 / 1.2244 | 0.482 / 0.532 |

At K=64, degree preservation improves p95 against frequency and original spectral
on all six sample seeds. Full-data median/p95 is 1.0194/1.5566 for frequency,
1.0097/1.4074 for original spectral, 1.0094/1.2450 for degree-preserved spectral,
and 1.0083/1.2310 for the combined variant. This supports a partition-quality gain
that is not only a sampling artifact. The combined variant has the best pooled
sampled median; degree preservation alone has the best pooled sampled p95.

Zero-result handling matters: frequency's maximum q-error is 432.59 at K=64,
driven by positive estimates for an empty join, not a 432-fold error on a positive
count. Frequency predicts positive values for all five empty queries on all six
seeds; each spectral variant does so for one empty query on all six seeds.
There are no false-zero predictions on positive queries. Positive-only K=64
median/p95: frequency 1.0281/1.4870, original spectral 1.0187/1.4637, degree
preservation 1.0161/1.2435, combined 1.0127/1.2333. Thus improvements remain after
excluding zero-result queries. See `summary.json` for per-seed metrics and counts.

Partition times include needed statistics, SVD and clustering; frequency is not
charged for rich profile construction. Sampling plus block-ID assignment adds
about 0.004 seconds per configuration. Loading/encoding takes 0.623 seconds and
is common to all methods. Truth generation is excluded. Measurements are local,
single-threaded numerical kernels, single-run component timings, not repeated
isolated end-to-end trials. Small timing differences should not be interpreted
as robust speedups. The adjusted spectral methods cost about five times the
frequency build time here, with under one second of partition construction.

## Verification and limitations

All 8,904 predictions completed. Every one of the 106 raw SQL answers agrees
with both grouped bag-semantics SQL and encoded SQL (212 equality checks).
Another 132 independent SQL checks validate full-data block estimates across
methods, templates and budgets. All matched-memory assertions passed.

Raw predictions/times are in `results.json`, full-data and positive-only summaries
in `report.txt`, maps in `partitions.npz`. This is preliminary evidence on a custom
workload, not a universal guarantee. In particular, only one table is sampled,
so these results do not establish behavior when every joined table needs sampling.
No C++ implementation or default partition strategy was changed.
