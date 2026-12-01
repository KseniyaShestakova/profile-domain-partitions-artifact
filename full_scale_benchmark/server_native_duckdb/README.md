# Native DuckDB PK+FK server campaign

Target: AWS EC2 `r7a.8xlarge`, Stockholm (`eu-north-1`), Ubuntu 22.04 or 24.04
x86_64, ordinary non-root login. This package does not provision AWS resources.
Use a persistent EBS volume with room for the bundle, compilation, fresh models,
and per-attempt data. Training intermediates can greatly exceed input size.

## Scope and relationship to the paper

The manifest freezes the **current** `output/pdf/profile_partitions_clean.pdf`,
its accompanying source description, exact SQL/truth, preserved data, estimator
settings and baseline source commits. The older server manifest is retained only
as recipe/data provenance; its older PDF hash is not the target of this package.

This is a **new native DuckDB execution cohort** using the paper's datasets and
estimator configurations. The paper's historical forced-left-deep execution
timings cannot be numerically reproduced by changing optimizer, indexes, CPU and
timing protocol. Its SKEW panel contains estimation results, not execution times.
Fresh results never substitute historical predictions or timings.

There are **55 jobs**: 14 STATS-CEB, 13 Financial, 15 IMDb-JOB-light, 13 SKEW.
STATS has 146 queries; Financial 106; JOB-light 70; SKEW 64.

| Method | STATS | Financial | JOB-light | SKEW |
|---|---|---|---|---|
| Our conditional counts (CC) | yes | yes | yes | yes |
| Serial V-optimal CC | yes | yes | yes | yes |
| FactorJoin (200 bins) | greedy | greedy | fixed_start_key | greedy |
| TKHist | yes | yes | yes | yes |
| BayesCard | yes | yes | yes | yes |
| Native DuckDB estimates | yes | yes | yes | yes |
| PostgreSQL 16.15 estimates, target 100 | yes | yes | yes | yes |
| PostgreSQL 19.0 estimates, target 100 | yes | yes | yes | yes |
| DeepDB RDC | interpreted | interpreted | generated | interpreted |
| DeepDB relationship ensemble | yes | yes | yes | yes |
| PRICE | yes | yes | yes | yes |
| Wander Join, 100 ms/call | yes | yes | yes | yes |
| LpBound | yes | yes | yes | yes |
| FactorJoin 100-bin progressive BN | yes | -- | -- | -- |
| Additional interpreted DeepDB RDC | -- | -- | yes | -- |
| FactorJoin 100-bin fixed-sample JOB | -- | -- | yes | -- |

Block sampling and workload-aware block sampling are excluded. FLAT, SumRDF,
the separate optimized FactorJoin supplement, partition ablations, sampling
sweeps and PRICE pretraining are excluded. SKEW uses the fixed paper data
`seed17_rho0.95_beta0.5`, **not all 24 database configurations**. Its historical
DeepDB relationship row is retained, and **interpreted DeepDB RDC is added as a
separate extension**. Dataset-specific FactorJoin variants are not added to SKEW.
The extra SKEW Wander Join
1/10-ms budgets and median-of-three ensembles are outside the agreed roster.
PRICE uses the fixed published weights; database statistics are built afresh.

Financial FactorJoin uses **greedy200, 2-dimensional factors**, replacing the
paper's historical naive200 row at the user's request. The existing training
compatibility adapter converts uniform budget dictionaries to the scalar GBSA
interface. For groups whose keys are all exactly unique, it uses the original
degenerate-group bucket constructor and records the exception; nontrivial
unsupported groups fail explicitly. Original 2D inference is retained; no
progressive-inference optimization or 100-bin configuration is added.
Historical naive metrics are labeled as provenance, not fresh greedy results.
JOB-light retains **fixed_start_key200**, and its separate sampling variant
retains **fixed_start_key100**.

### SKEW DeepDB RDC

`skew__deepdb` trains the original RDC ensemble on the three SKEW tables plus an
estimator-only dictionary containing each observed key exactly once. The existing
PK/FK schema transport adds this dictionary to model SQL for repeated-key joins;
it preserves multiplicity and predicates. **The DuckDB executor remains r/s/t.**
The relationship ensemble remains `skew__deepdb_relationship`.

Before training, `rdc_bridge_validation.json` checks the actual transported SQL
for all **320 connected query/subplan instances** against independent filtered
key-frequency products, using multiplicity-preserving grouped SQL. Exact counts
are validation-only; they are not passed to model training or online estimation.
After training, the model's SQL must match that audited transport.

The dictionary has no non-key modeled attributes. Upstream `max_rdc` otherwise
raises on an empty cross-feature comparison. A scoped compatibility callback
assigns **zero candidate correlation only to verified attribute-free dictionary
pairs**; real-table pairs use the unchanged upstream RDC routine. Pairs and
reasons are saved in `rdc_dictionary_compatibility.json`. Non-key dictionary
features are rejected rather than discarded. The callback is restored after
training, including on failure.

The existing RDC settings remain budget5, max3joins, 10,000 RDC rows/candidates,
sample caps 10m/10m/1m/1m/1m, post-sampling 10/10/5/1/1, learning threshold0.3,
RDC selection/max_variants1, overlap and indicator merging. The existing upstream
inner-COUNT/full-outer normalization caveat is retained, not silently corrected.
No reduced-data model or relationship-model fallback is used.

On the server, validate fresh full-size construction and a small online subset:

```bash
bash full_scale_benchmark/server_native_duckdb/smoke.sh --dataset skew --method deepdb --output server_runs/smoke_skew_rdc
```

This trains the full model; only online query count is limited. Use a fresh output
directory for this updated manifest. Local transport/native-boundary tests do
not establish successful full-size RDC training or Linux deployment.

## Latest cardinality-injection implementation

The package ships and hashes the current `full_scale_benchmark/native_optimizer.py`
and `native_duckdb/` sources. The integration patch targets **DuckDB v1.4.5**;
"latest" here means the latest repository integration, not an unsupported upgrade
to a different DuckDB release. Setup compiles Linux `libduckdb.so` from the bundled
official source archive and the exact shipped patch. It does not copy Mac binaries.
The source archive, injection sources and resulting binary all have hashes.

Filtered singleton and connected-subplan cardinalities enter DuckDB's native
optimizer. Native join enumeration, build/probe choices, physical planning and
ordinary optimizer passes remain enabled. No SQL join order is forced. Every
repetition prepares a new plan and DuckDB executes that prepared plan. The native
control clears the external estimate map and uses DuckDB's own estimates.
Unsupported/missing estimates fail explicitly; there is no native fallback.

## Indexes

PKs receive unique ART indexes, FKs nonunique ART indexes, with uniqueness,
non-null and catalog checks outside online timing. STATS has 20 indexes,
Financial 16, JOB-light 6. The six-table JOB projection retains `title.id` and
five `movie_id` columns; no synthetic fact-table IDs are added.

SKEW is a repeated-key many-to-many join workload with no natural PK/FK.
It receives three **nonunique** ART indexes, one on each table's `k`.
No uniqueness, dictionary table or FK constraint is added to its executor.
Learned estimators retain their existing lossless dictionary schema transport.
DuckDB chooses whether to use any index.

## Timing and validation

Each query in each dataset/method configuration receives:

1. Separate full-query CE: one untimed call, three timed fresh calls (paper CE).
2. Native end-to-end: **one untimed full warmup**, then **three timed attempts**.

Every end-to-end call recomputes all connected-subplan estimates; estimates are
not replayed from the separate CE phase. Online fields separately record CE and
bridge, native planning, execution, and their sum. The native control has no
external CE charge. Construction, loading, ANALYZE, indexes and warmup are excluded.

The shipped integration's sequence is:

```
CE + install map       [timed: estimation_and_bridge_seconds]
EXPLAIN + audit       [untimed; does not execute the query]
prepare fresh plan    [timed: native_planning_seconds]
read/check hook trace [untimed]
execute prepared plan [timed: execution_seconds]
check exact answer    [untimed]
```

Audit time increases campaign wall time but is excluded from reported times.
Untimed planning/trace checks can affect caches; this is a warm protocol, and the
same sequence is applied across methods. Execution is not repeated for auditing.
Native physical estimates and consumed-hook values are retained. Provably empty
plans may consume no overrides; the independently computed result still must match.

Queries run serially. DuckDB uses one thread and an 8 GB per-connection memory
limit; BLAS/OpenMP/Numba/NumExpr are pinned to one thread. Estimator database
servers are local and private. A shared file lock prevents overlapping cooperating
campaigns; keep the host free of unrelated workloads yourself. Training/builds
finish before each job's measurement and never overlap another measured job.

Failures are recorded for each warmup and all three attempts. Failed queries are
excluded from successful timing aggregates with coverage explicit; no imputed
times or cardinalities are used. Original FactorJoin JOB sampling numerical
failures and unsupported baseline subplans may remain. A finished matrix is not
a claim that every baseline supports every query.

## Transfer, setup and run

Extract the bundle into a **new server directory**, as the ordinary login user:

```bash
sha256sum -c cardinality-native-duckdb-server.tar.gz.sha256
mkdir -p cardinality-native
tar -xzf cardinality-native-duckdb-server.tar.gz -C cardinality-native
cd cardinality-native
bash full_scale_benchmark/server_native_duckdb/setup_linux.sh
```

Setup installs pinned dependencies, fetches pinned upstream baseline sources,
builds C++/PostgreSQL/XDB and patched DuckDB, and runs tiny correctness tests.
Standalone PostgreSQL has two distinct configurations, **16.15** (`postgres`)
and **19.0** (`postgres19`), each with private clusters, fresh target-100
statistics and the same one-warmup/three-repetition DuckDB execution protocol.
Both are built from official version-pinned sources after verifying official
SHA-256 files. Source/checksums and binary/version hashes are retained.
JOB sampling transport remains on 16.15; PRICE keeps its pinned PilotScope
PostgreSQL 13.1 fork. These engines must not be interchanged.
Network access and sudo for OS packages are required. No full models or workloads
are trained during setup. Linux legacy dependency installation and every full
baseline training path still require validation on the actual server; setup is
fail-fast and preserves logs rather than silently upgrading packages.

Inspect all fresh-build stages without running them:

```bash
.server/legacy/bin/python full_scale_benchmark/server_native_duckdb/runner.py plan
```

Start with a tiny native-control smoke check on all four datasets:

```bash
bash full_scale_benchmark/server_native_duckdb/smoke.sh --method duckdb
```

To smoke-test a particular external estimator, use a separate directory. `--limit`
limits evaluated queries, **not training data or model size**:

```bash
bash full_scale_benchmark/server_native_duckdb/smoke.sh --method conditional --output server_runs/smoke_cc
```

Run the complete fresh-build campaign inside tmux:

```bash
tmux new -s cardinality
bash full_scale_benchmark/server_native_duckdb/run.sh --output server_runs/native_pkfk
```

The runner builds each necessary model from the frozen data using the original
recipe, then runs the new measurement harness. All preparation commands, logs and
artifacts are kept. Fresh training is **additional** to the earlier 5.5-7.5-hour
estimate, which assumed existing models. Do not use that estimate for the first
fresh-build server campaign.

Repeat the same command to resume: intact terminal jobs are verified and skipped.
Resume is at job boundaries. Incomplete/failed jobs are retained; use
`--retry-failed` to build a new numbered attempt without overwriting them.
Queries with recorded numerical/unsupported failures are terminal coverage,
not automatically retried. A smoke directory cannot become a full-run directory.

```bash
bash full_scale_benchmark/server_native_duckdb/run.sh --output server_runs/native_pkfk --retry-failed
.server/legacy/bin/python full_scale_benchmark/server_native_duckdb/runner.py report --output server_runs/native_pkfk
```

Each stage has a 12-hour operational timeout, not a measured runtime prediction.
The 120-second query budget covers native prepare/execution, as in the existing
integration; external inference and untimed audits have separate failure paths
and are ultimately bounded by the stage timeout.

To replace earlier timeout results while retaining successful query samples,
use `--retry-timeouts`. Each retry builds a fresh model and measures only the
previously timed-out queries, with one new untimed warmup and three repetitions.
The merged result retains all other rows verbatim and records the immutable
source result hash and the superseded query indices. Reports use the replacement
rows, and retain timeout failures if the increased budget is still insufficient.
Successful pre-change rows retain their original 60-second budget provenance.

## Outputs

`server_runs/native_pkfk/` retains the frozen manifest, machine/environment
details, per-job status, numbered attempts, fresh training artifacts, logs,
per-query warmups and repetitions, injected maps, physical plans, hook traces,
exact-result checks, and build/source hashes. `summary.json`, `summary.csv` and
`report.md` are refreshed after each job. JSON includes CE/q-error and timing
median/p95/p99, model metrics and CC comparisons on identical successful SQL/truth
instances. Warmups are never included in the three-repetition aggregates.

## Local validation before delivery

The package's protocol tests exercise a real tiny PK+FK DuckDB control and an
external estimator through one warmup plus three fresh prepares/executions.
The existing injection and index suites also run against the current Mac engine.
The fixed SKEW loader/native-control path and the exact source/patch compatibility
are checked locally. This does not establish that the complete Linux installation
or every fresh baseline model has run successfully on EC2.


User-selected timeout reporting: each timed-out timed repetition is counted as 120 seconds for execution and total E2E; take query medians of three before aggregating. Raw failures remain unchanged and censored coverage is explicit. CE/planning components unavailable for a timeout are not fabricated. Other errors remain excluded.
LpBound CSV inputs use lowercase filesystem aliases to match the unchanged upstream loader on Linux. Financial and SKEW use direct DataFrame-to-DuckDB transport, without CSV loading.
