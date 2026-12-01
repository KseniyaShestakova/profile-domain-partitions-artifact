# SKEW-1: filter-induced join-key frequency shifts

[Results by generation configuration](per_configuration_20261126/report.md)
provide 12 separate combined latency/q-error tables (one for each seed and
correlation strength), including every measured method and Wander Join policy.
The [CSV](per_configuration_20261126/statistics.csv) also separates the three
filter families within each configuration.

The canonical dataset is saved as [SKEW-1](../datasets/SKEW-1/README.md), with
all full tables, SQL, exact cardinalities, checksums, standalone regeneration
and validation scripts. A portable [ZIP archive](../datasets/SKEW-1.zip) is
also available. It contains 12 database variants of three 61,095-row tables
each, and 48 statements per variant (576 query instances total).

The latest [combined comparison](serial_voptimal_20261126/report.md) adds native
Serial V-optimal(F,F) + Block and + CC to all prior methods, with latency and
q-error mean/median/p95/p99 in the same table. Both variants cover all 576
queries and passed independent NumPy/SQL checks. The
[combined CSV](serial_voptimal_20261126/combined_statistics.csv) retains all
cohorts; previous measurements remain unchanged.

The [full statistics report](full_statistics_20261126/report.md) gives mean,
median, p95 and p99 estimation latency and q-error for every measured method,
including Frequency Block and all Wander Join budgets/policies. Its
[CSV](full_statistics_20261126/statistics.csv) and
[JSON](full_statistics_20261126/statistics.json) include all dependence levels,
filter families, positive-result queries and a common successful subset.

The follow-up [nine-baseline comparison](baselines_20261124/report.md) and its
[implementation/reproduction notes](BASELINES.md) cover the same frozen 576
queries. The independent audit passed; the comparison includes coverage gaps,
paired median/tail error, and exact-zero predictions.

The completed [estimation-time and retained-state comparison](costs_20261124_v2/report.md)
adds a 1/10/100-ms original Wander Join budget sweep, single-call versus
three-call costs, and all baseline sizes. See [measurement definitions](COSTS.md)
and the [completed checkpoint](costs_20261124_v2/CHECKPOINT.md).

This controlled accuracy experiment keeps the unfiltered key frequencies fixed
while changing the dependence between a numeric filter attribute and a randomly
assigned latent key cohort. At dependence 0 the attribute is independent row
noise; at 1 it identifies the cohort exactly. Eight approximately balanced
cohorts give equality predicates roughly 1/8 selectivity at every setting.
The shift is measured using total variation between normalized filtered and
unfiltered join-key frequencies, rather than merely comparing row counts.

Each of three seeds has 2,048 keys and three tables with identical Zipf-like base
degrees. The same 48 queries cover two- and three-table star joins, aligned
cohort selections, disjoint cohort selections, and contiguous cohort ranges.
Dependence levels are 0, 0.5, 0.95 and 1. Disjoint selections at 1 deliberately
have zero true cardinality; those counts are explicitly reported. This is a
favorable test for attribute-profile partitioning, not evidence of general
workload superiority. The default workload has 576 query instances.

The existing C++ preprocessing/inference compares frequency Block, spectral
Block, and spectral conditional counts (CC). Both Block variants use 8,192
sample rows/table and a 64-block cap. CC uses the spectral Block serialized byte
size as its budget. Exact full-data block counts are diagnostic controls that
isolate partition smoothing from sampling. An independence oracle gets the exact
unfiltered join cardinality and exact marginal filter selectivities. It isolates
the failure of assuming unchanged key frequencies without introducing a weak
selectivity estimator. It is not an implementation of another published system.

No query literals or truth labels are supplied to preprocessing. All answers are
checked independently with DuckDB joins of SQL-grouped key counts. Fully covered
native CC estimates are checked against independent NumPy full-count block
contraction. Per-query SQL, selectivities, shifts, estimates, coverage, q-errors,
data hashes and native binary hashes are retained. No latency claims are made.

From the repository root:

```sh
PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/benchmark_exclusive.py \
  multidataset_study/bc-env/bin/python synthetic_filter_shift/run.py \
  --output synthetic_filter_shift/results_20261124
```

The driver defaults to `cpp/build-historical`, which supports conditional counts;
set `CARDEST_BUILD_DIR` to use another compatible build. Use a fresh output
directory for each run. The driver writes `results.json`, `report.md` and native
state/metrics under each seed/dependence/method directory. Outputs are separate
from the existing datasets, comparisons and manuscripts.

## Initial results (November 24, 2026)

The completed [576-query sweep](results_20261124/report.md) shows a substantial
benefit on this construction. At dependence 0.95, equality-filter TV distance
has median 0.831. Across all three families, median q-error is 4.28 for frequency
Block, 1.039 for spectral Block and 1.003 for spectral CC. The global-scaled
oracle has median q-error 11.04 despite exact marginal selectivities.

| Family at dependence 0.95 | Frequency Block median / p95 | Spectral Block median / p95 | Spectral CC median / p95 |
|---|---:|---:|---:|
| Aligned equalities | 3.85 / 28.6 | 1.02 / 3.23 | 1.00 / 3.20 |
| Disjoint equalities | 17.9 / 127 | 1.56 / 36.0 | 1.04 / 34.8 |
| Ranges | 2.59 / 5.37 | 1.01 / 1.28 | 1.00 / 1.28 |

CC equals the independent full-count spectral contraction on all 576 queries.
Thus it removes sampling error here but cannot repair within-block smoothing.
At dependence 1, spectral Block and CC correctly predict zero for 44 of 48
empty disjoint joins; four still receive large positive estimates. Their
empty-join p95 clamped q-error is about 104,000. This tail failure must accompany
any claim about the favorable median. The dependence-0 control also has finite
realized TV (about 0.193 for equalities) from per-key finite-row noise, although
its generator has independent attributes and median errors stay close to one.

All 576 SQL-grouped truth checks and all 576 fully covered native CC/NumPy
checks passed. All 12 CC synopses satisfy their matched Block byte caps.
