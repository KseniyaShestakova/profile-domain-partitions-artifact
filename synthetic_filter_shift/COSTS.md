# Estimation latency and retained inference state

This follow-up measures the same 576 synthetic target queries used by the
preceding accuracy study. The common benchmark machine lock covers the entire
serial campaign. Each of 12 seed/dependence cases has native spectral Block/CC
and nine baseline workers, isolated in their usual interpreter environments.
Native workers reload the frozen states and verify every timed prediction.
Other methods construct fresh models with the unchanged `baselines.py` transport
and configurations. Older accuracy measurements and code are preserved.

Every method starts from identical target SQL. The existing repository SQL
frontend parses the statement, then a common numeric compiler produces the same
IR as the workload generator. Roundtrip parity is checked before measurements.
Each query receives one untimed warmup and three timed calls. Two scopes are
recorded from the **same call** using `perf_counter_ns`:

- **SQL-to-estimate:** common SQL parse/IR construction, followed by the existing
  adapter and backend, through the returned cardinality.
- **IR-to-estimate:** the latter part only, including adapter SQL/IR
  serialization, backend parsing, planning, inference and result transfer.

Neither interval includes model construction/loading, file output, validation,
or warmup. State caches may warm; answer caching is not added. Native CC's
existing conditional summaries are model statistics, not query-answer caches.
There are no query executions or optimizer-plan quality measurements here.

Per-query latency is the median of its three calls; workload latency quantiles
are then computed over those query medians. Single-call accuracy pools the
actual individual call q-errors. Native deterministic estimates consequently
repeat, while each XDB call is a fresh random estimate. The report labels these
as pooled calls; finite-sample interpolated p95 can differ slightly from the
previous one-estimate-per-query quantile even for identical native predictions.

## Wander Join policies

The original XDB implementation is measured with sampling budgets **1, 10 and
100 ms**, always with 100 initial walk-order samples. These requested budgets
are not assumed to equal total latency: SQL conversion, planning, initialization,
and transport are included in measured time. Budget order rotates by query.
XDB's tables and indexes are prewarmed by its existing driver.

Two accuracy/cost points are reported per budget:

1. A single-call policy, using pooled individual-call accuracy and per-query
   median call latency.
2. The median of three predictions, using its q-error and the **sum of all three
   measured call durations**. This is the policy used for the preceding accuracy
   study; pairing it with one call's cost would understate the cost.

All three observations are saved. XDB does not expose a seed through this
driver, so its estimates can change across reruns. SumRDF's unseeded MinHash
construction can also change. Fresh model accuracy accompanies fresh latency;
older stochastic predictions are not paired with new timing measurements.

## Size accounting

Sizes describe serialized retained inference state, **not resident memory**.
Build/source exports, logs, interpreter/engine binaries and algorithm code are
excluded. In particular, the total experiment-directory size is not model size.

- Native Block: the actual text synopsis opened by the native session. The
  preceding pilot reported its equivalent build transport's binary size; this
  follow-up uses the actual deployed file. CC: packed synopsis plus exact-count
  sidecar. Native runtime encoded-column cache bytes remain in worker metrics.
- Learned baselines: existing serialized ensemble/model, schema/transport and
  required metadata accounting. TKHist: serialized inference models.
- LpBound: statistics-only deployment database, schema, metadata and numeric
  dictionaries. Source/build database is excluded.
- SumRDF: retained summary plus resource dictionary.
- PRICE: original statistics, shared pretrained checkpoint and exported
  PostgreSQL statistics. Runtime/catalog overhead is not isolated, so this is
  not a total PostgreSQL process/storage measurement.
- XDB: retained source heap tables, generated primary sampling row IDs and
  **all primary and join indexes**, measured by PostgreSQL relation sizes.
  This is the data/index state that sampling needs, rather than a compact model.
- DuckDB: isolated optimizer-statistics size is unavailable and shown as N/A.

The report shows per-method median bytes across cases; CSV/JSON also retain the
minimum and maximum. Each method's native file format is retained. These are
observed configurations, not equal-memory or equal-preprocessing comparisons.
PRICE upper-end range feature failures and unsupported SumRDF range predicates
remain explicit. The earlier lossless learned-model dictionary bridge is
unchanged; see [BASELINES.md](BASELINES.md).

## Reproduce

```sh
PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
MPLCONFIGDIR=/tmp/cardest-mpl-cache XDG_CACHE_HOME=/tmp/cardest-cache \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/benchmark_exclusive.py \
  multidataset_study/bc-env/bin/python synthetic_filter_shift/costs.py

PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python synthetic_filter_shift/validate_costs.py

PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python synthetic_filter_shift/plot_costs.py
```

The default output is `costs_20261124_v2`; use a fresh output for independent
measurements. The earlier `costs_20261124` is a preserved failed frontend-import
smoke test and contains no successful timing results. Local PostgreSQL
socket/shared-memory permission is needed for PRICE and original XDB.

The [report](costs_20261124_v2/report.md), [comparison CSV](costs_20261124_v2/comparison.csv),
per-worker observations/metrics, job logs and `validation.json` retain the evidence.
