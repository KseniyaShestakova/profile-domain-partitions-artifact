# SKEW-2 experiment

The [ten-seed frequency-provider comparison](frequency_ten_seeds_20261127/report.md)
adds the fixed SKEW data to manuscript Table 6: CC+sampling, 8,192-row sampling,
and byte-matched larger sampling. Thirty synopses are ten sampling seeds times
three configurations, all evaluated on the same 64 fixed queries; data are not
regenerated. The original measurement functions and compiled binaries are reused.
All 1,920 query estimates and 30 CC summary tables passed independent checks.

Standalone PostgreSQL 16.15 is also evaluated on SKEW in
`results_20261126/postgres_supplement_20261127/`, using the same stats-target-100,
no-index configuration as the paper. All 64 typed SQL statements match exact
PostgreSQL grouped-join answers, and statistics stay fixed across CE. Its measured
ANALYZE time is in Table 2 and CE/q-error in Table 3; catalog state size remains
unavailable. The general SKEW report/CSV include this new row. Tables 2 and 5
reuse saved baseline construction/state and three-build partition evidence.

The fixed SKEW dataset also has a fresh [eleven-strategy CC partition comparison](partitions_20261126/report.md),
using exactly the strategies displayed in manuscript Table 4. All 704 query
estimates and summary coverage values match independent factor evaluation;
all 33 deployed table summaries match SQL. Native binary hashes match the
historical comparison. [CSV](partitions_20261126/comparison.csv) includes
full-precision latency, q-error, state size, construction and coverage results.
Its timing excludes the common SQL frontend and its quantiles use one value
per query, matching Table 4. These differ from the SKEW-2 baseline report's
SQL-to-estimate timing and pooled repeated-observation quantiles.

The saved dataset is [`../datasets/SKEW-2`](../datasets/SKEW-2/README.md).
It adds independently permuted key frequencies, different cohort ranges,
and an independent `active` attribute to SKEW-1. Every query includes
`active=1` on every participating table. This is row-level independent
thinning, not key-level support removal: all keys remain in the full tables.

There are 24 database configurations: seeds 17, 29, 43; correlation strengths
0, 0.5, 0.95, 1; and beta 0.5, 0.25. Each configuration has 64 queries,
16 per family (aligned equality, different equality, aligned range,
different range), divided equally between two- and three-table joins.
Each of the three tables has 61,095 rows and columns `k,cohort,active`.

## Results

[`results_20261126/report.md`](results_20261126/report.md) has a combined
latency/q-error table for each seed/rho/beta configuration.
[`statistics.csv`](results_20261126/statistics.csv) additionally breaks results
down by query family and by positive ground-truth answers.
[`validation.json`](results_20261126/validation.json) records the final audit.
Until this audit succeeds, the generated reports are marked intermediate.
Raw estimates, timings, errors, logs and model artifacts remain in each
`results_20261126/<configuration>/<method>/attempt*/` directory.

The full campaign and final audit completed successfully: 336 model jobs,
71,280 timed observations, 23,040 independent native checks and 4,608
translated-SQL truth checks. Dataset/archive validation also passed;
the frozen SKEW-1 checksums are unchanged. Spectral CC's median latency
ranges from 0.444 to 0.484 ms across the 24 configurations, versus roughly
101 ms for a 100-ms Wander Join call. At rho=0.95, Spectral CC has lower
p95 and p99 q-error in all six seed/beta combinations. At rho=1 the result
is mixed, and Wander Join can have better tail accuracy. Consult the
per-configuration tables rather than treating this as a universal ranking.

An optimized FactorJoin supplement adds greedy100 with query-local parser,
BN and intermediate-factor reuse for seeds 17/29/43 at rho=0.95, beta=0.5.
Each call estimates the full query only and includes creation/destruction of
its cache; reuse across multiple optimizer subplans is outside this benchmark.
The original greedy200 FactorJoin rows are retained. All 192 optimized query
instances (576 observations) match uncached inference on the same greedy100
model, and their actual bridge SQL matches the saved exact answers.
See [`factorjoin_optimized_supplement/validation.json`](results_20261126/factorjoin_optimized_supplement/validation.json).
Every pre-existing numerical report row and all 336 original raw results are
unchanged. Original report copies and the supplement's raw models/timings are
retained inside `results_20261126/factorjoin_optimized_supplement/`.

Methods: Frequency Block, Serial V-optimal Block/CC, Spectral Block/CC,
DuckDB, FactorJoin, BayesCard, DeepDB, TKHist, LpBound, SumRDF, PRICE and
Wander Join. Wander Join is evaluated at 1, 10 and 100 ms, both per call
and as a median-of-three ensemble. FLAT remains unavailable because the
public implementation lacks the required relational estimation pipeline.
External algorithms/settings match SKEW-1; the new filter column is included
in their input schemas. FactorJoin/BayesCard/DeepDB use the same lossless
unique-key bridge as before. That bridge is not a fourth logical table.

## Measurement and validation

Each query receives one untimed warmup and three timed calls. Latency
includes the common SQL frontend and adapter/backend inference; model
construction, loading, warmup and validation are excluded. Per-query latency
is the median of the three calls, followed by arithmetic mean, median,
p95 and p99 across queries. Single-call q-error statistics pool all three
observations. Wander Join's ensemble uses the median estimate and sum of
the three call latencies. IR-only timings and serialized model sizes are
also retained in the machine-readable report.

Q-error is `max(max(estimate,1)/max(truth,1), max(truth,1)/max(estimate,1))`.
This convention matters for the 121 zero-answer instances. Positive-only
and family statistics let readers distinguish those cases. Failed or
unsupported queries are reported with coverage and are never imputed.
In particular, SumRDF does not support range filters; PRICE's original
feature pipeline rejects some upper-end range predicates.

All 1,536 exact answers were checked using independent SQL joins of grouped
key counts. Native estimates are checked against independent NumPy
evaluation, and CC counts against full-table SQL. The final audit also
checks the learned baselines' actual bridge SQL against the exact answers,
frontend parity, synopsis sizes/hashes and every recorded q-error.

## Isolation and checkpointing

Generation and estimation run under the repository's shared exclusive
benchmark lock. The neighboring experiment was held at its own checkpoint
before measurement. PRICE and Wander Join use fresh private PostgreSQL/XDB
clusters on ports 55449 and 55448; each is closed after its worker.
No SKEW-1 input or estimator implementation is modified.

The coordinator saves observations after every query and jobs after every
worker. Rerunning the same command reuses compatible complete/partial jobs;
failed attempts are preserved. The neighbor-held acknowledgement must be
renewed before a future rerun, and the neighbor must be resumed afterwards.

```sh
multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/benchmark_exclusive.py \
  multidataset_study/bc-env/bin/python skew2_study/experiment.py
```

Use `experiment.py --help` for case/method selection. LpBound workers use
their existing separate environment automatically. `data.py` generates
the dataset; `reporting.py` aggregates saved observations and performs the
final audit without running estimators.
