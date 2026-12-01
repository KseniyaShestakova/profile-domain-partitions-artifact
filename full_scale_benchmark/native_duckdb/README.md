# Native DuckDB cardinality injection

## Indexed comparison cohorts

The additional optimized FactorJoin matrix is queued by
`factorjoin_optimized_campaign.py`. Its standard-library-only waiting loop does
no model or benchmark work until the priority snapshot exists, remaining
baselines are held before data loading, and any SKEW-2 hold is explicitly
released. It then acquires `results/benchmark_machine.lock`. Training, regression
checks, all-connected-subplan parity validation, and nine fresh E2E jobs execute
inside that exclusive window. A terminal queue state releases the remaining
baselines only after the machine lock is released.

The supplement reuses STATS greedy100, trains a separate Financial greedy100
model, and trains JOB greedy100 while copying the exact existing sample-row
population into a new schema before the original bin-column construction runs.
No historical sample is resampled or changed. Upstream GBSA's uniform-budget
dictionary interface is adapted to its scalar argument; exactly unique groups
with no non-PK start key use the original bucket constructor with their
degenerate status recorded. Nontrivial unsupported groups fail explicitly.
BN datasets reuse conditional distributions, intermediate elimination factors,
and parsing within one query; JOB uses the original progressive batch API.
Model training, validation, and index construction are excluded from online E2E;
fresh sampling/filtering, transport, inference, planning and execution remain
included. Applicability and parity results are saved separately from timing.

`indexed_campaign.py` waits for the existing no-index campaign finalization and
the fixed query-57 retry to finish, then runs all PK-only jobs before all PK+FK
jobs. Each treatment retains the existing dataset-specific configurations:
15 STATS, 14 Financial, and 16 JOB-light (45 jobs per treatment). It writes fresh
result directories and incremental `comparison.json`, `comparison.csv`, and
`comparison.md` files covering all three physical designs. Original no-index
results and retry results are hash-checked for preservation.

`indexed_executor.py` defines the complete physical index manifest. PK columns
receive unique ART indexes after non-null/uniqueness checks; FK columns receive
nonunique ART indexes. No referential constraints or synthetic columns are added.
The current six-table JOB-light projection retains only `title.id` as a PK;
its five `movie_id` columns receive the FK indexes. STATS has 8 PK and 12 FK
indexes; Financial has 8 PK and 8 FK indexes. DuckDB decides which access paths
to use. Saved EXPLAIN plans document planned scans, not actual dynamic index use.

Index construction and validation are outside online timing. Online E2E retains
fresh estimation/transport, native planning, and execution, with the original
three repetitions and 60-second query budget. Workload statistics aggregate
per-query repetition medians; speed-up comparisons match successful SQL/truth
instances and retain explicit coverage. The native DuckDB control uses native
estimates; other methods use the same cardinality-injection path as before.
The prior STATS PRICE historical-prediction drift audit flag is preserved in
the combined report. This is a DuckDB ART experiment, not an indexed PostgreSQL
reproduction.

The indexed workers configure their executor inside isolated processes; the
existing no-index integration and runners are not modified. Validate with:

```sh
CARDEST_NATIVE_DUCKDB_LIBRARY="$PWD/full_scale_benchmark/native_duckdb/build/libduckdb.dylib" \
  multidataset_study/bc-env/bin/python -m unittest discover \
  -s full_scale_benchmark/native_duckdb -p test_indexed_executor.py -v
```

This research patch targets **DuckDB v1.4.5**, matching the installed benchmark
engine. It replaces filtered relation and join-subset cardinalities inside the
native optimizer. Native join enumeration, build/probe selection, physical
operator selection, and all ordinary optimizer passes remain enabled. It does
not force a SQL join order. Native distinct counts, min/max statistics, and cost
formulas remain DuckDB's own; injecting cardinalities does not guarantee that
every physical choice changes or becomes optimal.

The bridge is restricted to this benchmark's inner equijoins and unique table
names, with all filtered connected-subquery estimates supplied for each query.
It is a source patch and C API research client, not a general extension API.
The map is thread-local; use one planning thread and one connection at a time
per process. Clear it before any other statement. Missing estimates raise an
error, including unsupported estimator subplans; no native estimate is silently
substituted. Projection lineage is resolved from underlying logical scans.

The patch updates relation statistics and scan/filter logical cardinalities
before native leaf plans are constructed, then overrides the cardinalities
requested by native join costing and join reconstruction. The chosen logical
cardinalities flow into native physical planning. Every benchmark attempt saves
the consumed native subset trace and independently checks the cardinalities of
scans and joins in its physical EXPLAIN. Tests include changing the preferred
join subset, clearing overrides, and rejecting incomplete maps.

## Build and validate

Download and extract the official source archive at
<https://github.com/duckdb/duckdb/releases/tag/v1.4.5>, then:

```sh
python3 full_scale_benchmark/native_duckdb/patch_source.py /tmp/duckdb-1.4.5
cmake -S /tmp/duckdb-1.4.5 -B /tmp/duckdb-cardest-build \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_UNITTESTS=OFF -DBUILD_SHELL=OFF \
  -DSKIP_EXTENSIONS=parquet -DOVERRIDE_GIT_DESCRIBE=v1.4.5 \
  -DCMAKE_CXX_FLAGS_RELEASE='-O2 -DNDEBUG'
cmake --build /tmp/duckdb-cardest-build --target duckdb -j 4
CARDEST_NATIVE_DUCKDB_LIBRARY=/tmp/duckdb-cardest-build/src/libduckdb.dylib \
  multidataset_study/bc-env/bin/python full_scale_benchmark/native_duckdb/test_injection.py
```

The patcher expects an unmodified tree and writes `duckdb-v1.4.5.patch` alongside
itself. On Linux, use `libduckdb.so` in place of the macOS `.dylib` filename.
The C API client loads this engine separately from the installed Python wheel.

## Run JOB-light

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/native_duckdb/run_job.py \
  --library full_scale_benchmark/native_duckdb/build/libduckdb.dylib \
  --output full_scale_benchmark/results/native_duckdb_job_20261125
```

The default cohort includes CC, block sampling, workload-aware sampling, native
DuckDB, original FactorJoin, original BayesCard, generated and interpreted
original RDC DeepDB, and LpBound. Existing model artifacts are reloaded and
construction costs attributed. Cardinality inference and execution are fresh.
The original DeepDB normalization caveat remains applicable to its saved model.
Each method gets a separate process, runs serially, and retains incremental
evidence and errors. Use `--methods` to select a subset. Never reuse a populated
output directory for a new cohort.

`optimizer.execute` selects this integration only when
`CARDEST_NATIVE_DUCKDB_LIBRARY` is set. Existing reproduction entry points that
call it can therefore use the native integration without changing their model
implementations. The native data loader verifies row populations and schemas
against the original executor and creates the same numeric tables in memory
before ANALYZE. Full IMDb uses the existing numeric source database. Other
workloads use a temporary exact DuckDB snapshot of the original executor tables,
preserving types and NULLs without CSV conversion. It is removed after loading.

## Three-dataset matrix

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/native_duckdb/run_matrix.py \
  --library full_scale_benchmark/native_duckdb/build/libduckdb.dylib \
  --output full_scale_benchmark/results/my_native_duckdb_matrix
```

This covers STATS-CEB, Financial and full JOB-light, all selected faithful
baseline rows, serial V-optimal, and the three C++ count providers. The new
STATS 100-bin progressive BN and JOB-light fixed-sample FactorJoin variants are
additional named rows; the older 200-bin BN rows remain separate. The JOB-light
sampling variant retains the original numerical failure on query index 16.
FLAT and SumRDF remain explicitly unavailable under the current evidence
selection. `--import-job-cohorts` can link completed native JOB-light cohorts
without copying or replacing their results. `--after-campaign` prevents
overlapping measurements. Local estimator servers are started only when needed
and stopped only if the campaign started them.

The matrix report links historical references and compares only identical
successful SQL/truth instances, retaining coverage and the difference in timing
protocols. Native simplification of provably empty queries is permitted and
explicitly recorded; result-count verification still applies. Such plans may
consume no injected estimates because no relation remains to optimize.

Online time includes fresh estimation of all connected subsets, bridge
installation, native prepare/optimization, and execution. Each repetition
prepares a new plan. Estimates are collected before native planning, rather
than calling a Python estimator from inside a C++ optimizer callback. This
charges all connected subsets, including candidates the native search might
never request. The native DuckDB control has no external-estimation charge.
Audit EXPLAIN, trace validation, source loading, and synopsis loading are outside
online time. The query timeout covers native prepare and execution; estimator
failure is recorded separately by the calling worker.

The result contains `estimation_and_bridge_seconds`, `native_planning_seconds`,
`execution_seconds`, `planning_and_estimation_seconds`, and `total_seconds`.
The report aggregates per-query medians over three repetitions. Partial
coverage is explicit. Do not compare these timings against the historical
forced-left-deep protocol as a controlled speedup experiment.
