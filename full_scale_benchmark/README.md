# Multi-baseline integration experiments

## Frozen clean-paper Linux campaign

For `output/pdf/profile_partitions_clean.pdf`, use [server/README.md](server/README.md).
Its frozen manifest separates 73 main comparison jobs from 35 partition-ablation
jobs, pins input/source versions, and provides Linux installation, fresh training,
resumable execution, persisted measurements and table generation. This is a
separate reproduction target from the evolving write-up below.

## Current write-up: start here

Use [REPRODUCING.md](REPRODUCING.md) for the current source selection, exact
setup/rerun/validation commands, all reported experiment families and PRICE.
The scripts accept the portable
[reproduction configuration](reproduction/reproduction.json); they do not need
this developer's interpreter/cache locations. The current documentation and
artifact audit can be run without launching benchmarks:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/reproduce.py audit
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/reproduce.py plan --output full_scale_benchmark/results/fresh_online --save rerun-plan.json
```

The full isolated regeneration check is now available as
`reproduce.py check-report --output NEW_CHECK_DIRECTORY`. The November 13 check
reproduced the current 75-source report, all 225 speed-up summaries and all
516 LaTeX table rows; the complete 64-page PDF text matched and visual QA passed.
The published measurements and PDF were unchanged. Details are recorded in
`results/report_regeneration_20261113/regeneration_validation.json`.

The following dated sections retain historical scope. Where their status differs
from the current runbook/source manifest, the latter selects the current results.
Original PRICE now has full online CE and shared-optimizer/DuckDB E2E measurements
on STATS-CEB and full IMDb: 216/216 queries, three successful repetitions each,
no count mismatches/timeouts in that cohort. Online PG EXPLAIN features are timed;
all query execution is DuckDB. The 300-second censoring policy remains in force.

## Original-artifact reproduction work (November 2026)

The main common STATS workload is **STATS-CEB, 146 full queries**. A dataset
called `stats` in the scripts means that database and workload, unless a script
explicitly selects an original artifact's separate workload. PRICE's bundled
2,749 STATS queries contain all 146 full STATS-CEB queries plus subplans.
Only the verified full-query subset belongs in the common accuracy comparison;
aggregate accuracy over all 2,749 queries is a separate artifact check.

`reproduction/run_original.py` runs pinned upstream CLIs in isolated exports of
their Git commits. It does not install the old schema/estimator monkeypatches.
It records commands, stage wall times, dependencies, failures, and source hashes.
A successful process exit is **not** automatically marked a complete paper
reproduction: query coverage and timing boundaries must also be checked.

```sh
# Original FactorJoin STATS-CEB preprocessing, training and subplan inference.
# Its current pinned source needs the newer pomegranate private API; isolate it
# from the legacy pomegranate used by BayesCard.
multidataset_study/bc-env/bin/python -m pip install --target full_scale_benchmark/reproduction/deps_factorjoin --no-deps pomegranate==1.1.2 apricot-select==0.6.1
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_original.py factorjoin --dependency-path full_scale_benchmark/reproduction/deps_factorjoin --output full_scale_benchmark/results/my_original_factorjoin

# Evaluate that actual model on the common 146 full queries and shared optimizer.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/factorjoin_stats.py --artifact full_scale_benchmark/results/my_original_factorjoin --output full_scale_benchmark/results/my_common_original_factorjoin

# Original full-IMDb pipelines: --data contains the six original headerless CSVs.
# These require working PyTables/HDF5, not the former pickle substitution.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_original.py bayescard --data full_scale_benchmark/reproduction/data/imdb --output full_scale_benchmark/results/my_original_bayescard
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_original.py deepdb --data full_scale_benchmark/reproduction/data/imdb --output full_scale_benchmark/results/my_original_deepdb

# Separate PRICE checkpoint reproduction on its own original workloads.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/price_checkpoint.py --datasets imdb stats --output full_scale_benchmark/results/my_original_price
```

Use `--plan-only` on the original CLI runner to inspect commands before expensive
training. Use `--resume` with the same output to retry failed stages; successful
stages and previous failure records are retained. Only resume an unchanged source
export and unchanged input data. Failed stages are not counted in successful
preprocessing time. `factorjoin_stats.py` converts numeric timestamp literals back
to the authors' timestamp SQL syntax, and uses the original single-table BN for
the optimizer's singleton subplans. It does not replace binning or join inference.

The reproduction requirements differ by method:

| Method | Closest original pipeline and remaining distinction |
|---|---|
| Ours | Always the Eigen C++ preprocessing and inference. Include input conversion/serialization separately from native construction, and include per-query parsing and preparation in online latency. |
| FactorJoin | Original STATS schema, timestamp conversion, greedy 200-bin partitioning, two-dimensional distribution model, and original inference. Its original E2E uses modified PostgreSQL; the shared DuckDB experiment is a separate controlled comparison. |
| BayesCard | Full IMDb JOB-light: authors' HDF preparation, 10 million sampled join rows per relationship, Chow–Liu structure learning on 200,000 rows, original ensemble planner, exact-jit inference. Pairwise models themselves are part of its original pipeline; the earlier 100,000-row models were smaller adaptations. Extensions to other databases require proper schema and ensemble metadata. |
| DeepDB | Full IMDb JOB-light: original RDC-based ensemble selection, budget factor 5, at most three joins, and 10m/10m/1m/1m/1m sample schedule. The original join-size backend is PostgreSQL; our explicit backend substitution uses exact DuckDB COUNTs, retaining all SQL/counts in training_counts.jsonl. Generated C++ inference is built and evaluated separately: it changes predictions versus interpreted inference, so its own accuracy accompanies its timings. |
| DuckDB | Native statistics and EXPLAIN on the same typed database. Record engine version; separate loading, ANALYZE and optimizer time. Isolated statistics storage is not exposed by the existing adapter and must remain unavailable rather than zero. |
| FLAT | Public FSPN library is available, but the original relational ensemble/SQL pipeline has not been located. Do not relabel a newly constructed FSPN baseline as a reproduced FLAT system. |
| SumRDF | Original RDF summarizer/reasoner. None of our relational workloads is an original RDF benchmark. Row-to-RDF conversion is an explicit extension; unsupported SQL filters must not be dropped or replaced with truth-based selectivities. |
| PRICE | Published checkpoint is authorized. Original SQL feature extraction, 40-bin statistics and model are used in the reproduction check. Published statistics and PostgreSQL estimates are reused there; their construction time is unknown, not zero. Financial and TPC-H are in the published pretraining list, so they are not unseen-database tests. |
| Wander Join | Authors' XDB `sigmod16_stable` implementation, PostgreSQL 9.4.2 fork, commit `8e9dc8c35b0792c01fe477232a0837a9eb70d32c`. Measure index construction/storage, warm versus cold buffers, time budgets and adaptive walk-order selection. The previous fixed-order 1,000-walk Python implementation is only a reference baseline. XDB is built and all 146 STATS-CEB queries complete CE and E2E. A recorded executor patch rejects NULL join-key walks; common numeric table encoding and generated primary row IDs remain explicit adaptations. |
| LpBound | Original statistics configuration (5,000 MCVs, 128 buckets, p_max 10) and query transformations. Report full frontend-plus-solver latency separately from the authors' native LP-only timing. The native input converter needs equivalent inequality-direction normalization; raw inputs fail parity. Original PostgreSQL E2E is distinct from our shared DuckDB optimizer. |

The existing seven-dataset integration tables below remain preliminary evidence
from their recorded adapters. They must not be relabeled as original-paper
reproductions. The new reproduction work has **not yet completed** every method
or every dataset.

The PRICE checkpoint check completed all 766 original IMDb queries and all 2,749
original STATS queries (`results/price_original_checkpoint_20261105`). Median /
p95 q-error under the authors' **add-one** convention is 1.7771 / 15.4516 and
1.8709 / 35.5513, respectively. CPU batching is checked against single-query
evaluation for eight queries per dataset. Reported forward-pass amortized times
exclude SQL feature extraction and PostgreSQL estimation; they are not comparable
to the full online CE latency in our common tables. Raw queries, predictions,
coverage, hashes and timing scopes are retained in the result JSON files.

### Validated common-workload runs

```sh
# Original-model online evaluation and shared DuckDB join-order experiment.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/bayescard_imdb.py --artifact full_scale_benchmark/results/bayescard_original_20261105 --output full_scale_benchmark/results/my_bayescard_common
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/deepdb_imdb.py --artifact full_scale_benchmark/results/deepdb_original_20261105 --output full_scale_benchmark/results/my_deepdb_common
# Generate/compile the upstream C++ inference first for a newly trained DeepDB artifact:
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/deepdb_codegen.py --help

# Extract PRICE full-query predictions only after checking SQL equivalence and truths.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/price_common_subset.py --help

# Serial online comparison of validated integrations, plus ours/DuckDB on all seven datasets.
# This command does NOT silently substitute older adapters for missing original pipelines.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_validated_comparison.py --output full_scale_benchmark/results/my_serial_original --execution-repeats 3
```

BayesCard's bundled final JOB-light query contains `production_year>200`; the
common workload uses `>2000`. The corrected common SQL is saved in
`bayescard_original_20261105/common_joblight.sql`. Its original-CLI predictions
agree with our online wrapper on all 70 queries (within printed precision).
BayesCard reuses the authors' published ensemble-planner/RDC metadata: its
construction time is unavailable, while its bytes are included in state size.
Fresh HDF preparation and BN training therefore do not constitute the complete
from-scratch preprocessing cost; the report marks that partial cost with `*`.
DeepDB's generated original CLI and wrapper agree exactly on all 70 queries.
Generated and interpreted DeepDB predictions differ on 26 queries; they are
separate variants, not interchangeable accuracy/timing sources.
FactorJoin receives original full-query SQL: equivalent reordering of SQL
changed its predictions on three queries in a recorded parity check. Optimizer
subplans are serialized from the common query representation.

PRICE's verified full STATS-CEB subset has median/p95 q-error 4.984/345.341
under the common clamp-at-one convention. Published full-query truths match all
146 queries. Seven IMDb full-query truths differ slightly between snapshots;
`verified_common_full_queries.json` preserves those differences. Published
features do not establish online preprocessing, estimation, or E2E costs.

### Report the original-pipeline experiments

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_validated.py full_scale_benchmark/results/xdb_stats_ceb_full_20261105 full_scale_benchmark/results/serial_original_comparison_20261105 full_scale_benchmark/results/xdb_other_datasets_20261105 full_scale_benchmark/results/lpbound_common_integer_sql_20261105 full_scale_benchmark/results/deepdb_original_interpreted_common_20261105 --price-subset full_scale_benchmark/results/price_original_checkpoint_20261105/verified_common_full_queries.json full_scale_benchmark/results/price_statistics_stats_20261105/checkpoint_evaluation/verified_common_full_queries.json --output full_scale_benchmark/results/serial_original_comparison_20261105/report.md
```

Only explicit inputs are used. Later directories take precedence for the same
method/dataset; do not pass a partially finished replacement when reporting a
completed run. The report shows mean E2E, matched-query arithmetic/geometric mean
speed-ups and median/p95/p99 speed-ups, plus odd-index held-out accuracy.
Preprocessing for ours includes input conversion and session loading, not just
the faster native construction stage. Original-model construction costs are
attributed to source artifacts; some were measured while setup work ran.

`run_xdb_matrix.py` runs the remaining datasets serially. Its `--wait-for`
accepts another runner's `jobs.json`, preventing overlap between benchmark
queues. `run_validated_comparison.py --only lpbound_common` reruns only that
integration, for example after correcting subplan SQL serialization. The
original LpBound parser misclassifies negative decimals such as `-2.0` as joins;
the wrapper writes equivalent integer thresholds (`-2`) for STATS subplans.
Full-query SQL and the estimator remain unchanged.

`price_statistics.py` runs the original histogram, summary, fanout and table-size
generators on STATS-CEB with published column-type metadata. It converts UTC
microseconds to the verified PRICE timestamp encoding. The CLI uses a separate
Pandas 2.2 environment for those scripts. Generated files have `gen_` prefixes,
whereas inference expects filenames without that prefix; published and rebuilt
statistics must be distinguished and checked before associating their costs
with checkpoint accuracy. This does not include PostgreSQL statistics generation
or neural pretraining. Environment snapshots are in
`reproduction/environment-legacy.freeze.txt` and
`reproduction/environment-lpbound.freeze.txt`.

The November 5 validated round completes ours, DuckDB and original XDB Wander
Join on all seven workloads; original FactorJoin and LpBound on STATS-CEB; and
original BayesCard plus generated/interpreted DeepDB on full IMDb JOB-light.
All these runs have full CE and shared-optimizer E2E coverage. The corrected
LpBound run supersedes the earlier 127/146 E2E run without changing full-query
estimates. Tests include ten integration-contract checks, original-CLI prediction
parity for BayesCard and generated DeepDB, and XDB's known-count NULL-join test.

PRICE statistics generation on STATS-CEB took 7.178 s in the original scripts,
plus 2.265 s to load/convert inputs. Its inference statistics occupy 74,077 bytes,
before the shared checkpoint and PostgreSQL state. This is **not** complete
PRICE preprocessing/storage. Rebuilt versus published statistics produce
median/p95 q-errors 4.982/425.371 versus 4.984/345.341 on the 146 full queries,
using the same published checkpoint and cached PostgreSQL estimates.
`price_statistics_stats_20261105/rebuilt_statistics_validation.json` records the
statistics differences and corrects the initial manifest's storage total, which
counted both published and generated files. That historical report uses rebuilt STATS accuracy
and leaves online timing/E2E unavailable. The current shared-engine PRICE row
supersedes it; see REPRODUCING.md. Interpreted DeepDB has its own row;
its accuracy is not paired with generated-code latency.

Still incomplete: native-equivalent cross-dataset pipelines for the learned
baselines, filtered relational SumRDF,
and the unavailable original multi-table FLAT pipeline. Earlier adapted results
are retained separately and never inserted into missing cells of this report.

### LpBound and original Wander Join

LpBound uses a separate Python 3.12 environment (`reproduction/lp-env`) with
DuckDB 0.10.1 and OR-Tools 9.12.4544. The scripts preserve the original
5,000-MCV/128-bucket/p_max=10 configuration.

```sh
full_scale_benchmark/reproduction/lp-env/bin/python full_scale_benchmark/reproduction/lpbound_stats.py --help
cmake -S full_scale_benchmark/reproduction/lp_native -B full_scale_benchmark/reproduction/lp_native/build -DCMAKE_BUILD_TYPE=Release
cmake --build full_scale_benchmark/reproduction/lp_native/build --parallel 4
full_scale_benchmark/reproduction/lp-env/bin/python full_scale_benchmark/reproduction/lpbound_native_check.py --help
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/lpbound_common.py --artifact full_scale_benchmark/results/lpbound_original_stats_20261105 --output full_scale_benchmark/results/my_lpbound_common

# XDB must be built/installed and its private cluster initialized first.
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/xdb_common.py stats --output full_scale_benchmark/results/my_xdb_stats --budget-ms 100 --execution-repeats 3
```

Native LpBound dependencies are HiGHS v1.10.0 and nlohmann/json v3.11.3 under
`vendor/LpBound/src/lpbound/cpp_solver/{HiGHS,json}`. The portable CMake target
builds the authors' sequential C++ source. Its input assumes zero-RHS Shannon
inequalities are `>= 0`; `lpbound_native_check.py --normalize-directions`
negates `<= 0` coefficients without changing the inequality. The unnormalized
failure and normalized validation are both retained. Native LP-only time
excludes SQL parsing, statistics lookup, LP generation and input loading.
The shared-optimizer runner measures the complete Python frontend/OR-Tools
pipeline including IPC; it does not claim to measure a complete native frontend.
Stored base-table counts provide conservative bounds for singleton subplans.
The retained database size includes build/source tables; isolated synopsis
storage is unavailable rather than reported as zero.

XDB is pinned to `8e9dc8c35b0792c01fe477232a0837a9eb70d32c`.
Apply `reproduction/patches/xdb_null_join_key.patch` to a clean checkout.
Build with Bison 3.x (regenerate `src/backend/parser/gram.c` when necessary),
`--without-readline --without-zlib`, and an absolute installation prefix
outside the source tree, such as `reproduction/xdb_install`. Do not use an
`install` subdirectory of the source on case-insensitive filesystems: it
collides with upstream `INSTALL`. The validated macOS CFLAGS were
`-O2 -Wno-error=implicit-int -Wno-error=implicit-function-declaration`.
Initialize a private cluster in `reproduction/xdb_data` using that installation's
`initdb` and share directory. `xdb_server.py` manages its lifetime on port 55433.
The NULL-key patch treats SQL NULL join keys as failed walks, preserving zero
contribution. Source tables, generated row IDs and all indexes are charged to
retained storage. Timings include adaptive initial sampling and SQL planning,
so a 100 ms walk budget can take more than 100 ms online.

This directory runs fresh models and online estimates over the repository's
seven existing dataset/workload combinations. It does not read archived baseline
predictions. Our estimator always uses the Eigen C++ implementation, including
preprocessing and a persistent native inference session. Python orchestrates the
jobs, converts inputs, and implements the common join-order search.

These are integration experiments, not a finished VLDB comparison. Consult the
coverage and failure tables in `results/comparison.md` before comparing numbers.
Some baselines have incomplete adapters or unsupported queries; FLAT's public
FSPN code lacks the relational pipeline. Current models have different budgets.
The November 3 runs overlapped installation/validation and are unsuitable for
publication-quality latency ratios. Repeat the serial runner on an idle machine.

## Setup

Run commands from the repository root. The validated interpreter is
`multidataset_study/bc-env/bin/python` (Python 3.9.6). Its exact installed packages
are recorded in `environment.freeze.txt`; isolated additional dependencies are
listed in `setup.py`. This is a legacy environment: installing current versions
of pomegranate or NumPy is not an equivalent reproduction. On another machine,
create a Python 3.9 environment and install the recorded versions, resolving
platform-specific wheel availability before running the benchmark. The C++
library is portable; not all upstream Python baseline dependencies have been
validated on Windows or other architectures.

```sh
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/build --parallel 4
multidataset_study/bc-env/bin/python full_scale_benchmark/setup.py --fetch --deps --sumrdf-java
multidataset_study/bc-env/bin/python full_scale_benchmark/setup.py --verify
multidataset_study/bc-env/bin/python full_scale_benchmark/test_contract.py
multidataset_study/bc-env/bin/python full_scale_benchmark/verify_native_session.py
ctest --test-dir cpp/build --output-on-failure
```

CMake requires Eigen. SumRDF requires a JDK (`java` and `javac`). Its official
archive is about 2.2 GB; setup verifies the pinned SHA-256, extracts its executable
and bundled dependencies, and compiles our small persistent line-protocol wrapper.
Git repositories and commits are pinned in `sources.json`; setup refuses to
replace an existing different checkout. The FLAT checkout verifies availability
of FSPN code but does not make FLAT join experiments runnable.

The dataset loaders reuse the existing prepared inputs; they do not download a
substitute dataset. See `sampling_study/run.py` and
`cpp/tools/benchmark_full_preprocessing.py` for input paths. Labels are saved
exact counts; every successful execution is checked against its saved label.

## PostgreSQL for PRICE

Standalone PostgreSQL native CE is also available as method `postgres`, without
PRICE's feature extraction or pretrained model. See
[the standalone PostgreSQL protocol](POSTGRES_BASELINE.md) for fresh seven-dataset
CE/shared-engine E2E experiments, typed predicate transport, ANALYZE timing,
coverage-aware validation, and clean-paper integration. Native statistics storage
is unavailable rather than reported as zero or as diagnostic export bytes.

PRICE's published feature pipeline uses PostgreSQL cardinalities. A local server
is required even though measured query execution uses DuckDB. The evaluated
cluster is isolated from user databases, in `full_scale_benchmark/postgres-data`,
port 55432. Install PostgreSQL 16 using your platform's package manager. On this
Mac the executables are under `/opt/homebrew/opt/postgresql@16/bin`.

```sh
# Run initdb only for a NEW cluster directory.
initdb -D full_scale_benchmark/postgres-data
pg_ctl -D full_scale_benchmark/postgres-data -l full_scale_benchmark/postgres.log -o '-k /tmp -p 55432 -h 127.0.0.1' start
export CARDEST_PRICE_PG_DSN='dbname=postgres host=/tmp port=55432'
```

On Windows use a TCP DSN (host `127.0.0.1`) and omit `-k /tmp`. Configure local
authentication for your environment. The adapter creates a new schema per run,
loads encoded source tables, computes statistics, and queries EXPLAIN. It leaves
that schema in the isolated cluster for inspection; use a fresh output name.
Database ingestion and published neural pretraining are not counted as
PRICE's per-dataset synopsis construction. Pretraining cost is unknown, not zero.

## Run

All jobs use fresh subprocesses and are serial within one invocation. Use a new
output directory for each run; existing evidence is never overwritten.

```sh
# Small integration check, not a full-workload result:
multidataset_study/bc-env/bin/python full_scale_benchmark/run.py --datasets tpch_0.01 --methods ours factorjoin bayescard duckdb deepdb price wanderjoin lpbound sumrdf flat --limit 2 --execution-repeats 1 --output full_scale_benchmark/results/my_smoke

# Full existing workload matrix; defaults include all seven datasets and ten methods:
multidataset_study/bc-env/bin/python full_scale_benchmark/run.py --output full_scale_benchmark/results/my_full --repeats 3 --execution-repeats 3 --query-timeout 30 --job-timeout 3600

multidataset_study/bc-env/bin/python full_scale_benchmark/report.py full_scale_benchmark/results/my_full --destination full_scale_benchmark/results/my_full/report.md

# Shut down the isolated PostgreSQL server after PRICE finishes:
pg_ctl -D full_scale_benchmark/postgres-data stop
```

`--datasets` and `--methods` accept subsets. Dataset identifiers are `stats`,
`imdb_1pct`, `imdb_full`, `financial`, `tpch_0.01`, `tpch_0.1`, `tpcds`.
`--walks` defaults to 1000 and `--training-rows` to 100000 per relationship.
`--skip-execution` runs the other metrics only. Cardinality estimation completes before execution starts, preserving accuracy coverage if execution exhausts the job limit.

To rerun BayesCard/DeepDB online calls without retraining, use
`replay_learned.py --output full_scale_benchmark/results/my_replay`. It discovers
saved models from `results/report_inputs.json`, recomputes predictions, checks
all previously successful estimates against their source run, and executes the
shared optimizer. Preprocessing and storage metrics are explicitly attributed
to the source run, not measured again. You can also pass `--reuse-result PATH`
to `run_one.py` for one saved-state run. LpBound also supports replay using
`replay_learned.py --methods lpbound --output ...`. No archived answer is used as an estimate. Query execution has its own
interrupt timeout; a job timeout also covers loading, construction and planning. Periodic five-minute stack dumps are diagnostics; actual timeout status is recorded in `jobs.json`.
Timeouts kill the job's child processes (including its JVM). They are recorded as
missing/censored observations, never successful zero-cost estimates.

To combine corrected runs, pass multiple output directories to `report.py`;
later directories replace earlier results for the same dataset/method. Do not
mix smoke runs with full-workload results. The report includes paired accuracy
and execution comparisons on the intersection of successful queries.

## Dataset scope

| Identifier | Workload size | Scope |
|---|---:|---|
| stats | 146 | Official full STATS-CEB simplified eight-table database and 146-query workload; verified against upstream Git blobs on November 4, 2026 |
| imdb_1pct | 70 | Existing 1% IMDb workload |
| imdb_full | 70 | Full six-table IMDb JOB-light inputs |
| financial | 106 | Existing Financial relational workload |
| tpch_0.01 | 53 | TPC-H SF 0.01 |
| tpch_0.1 | 53 | TPC-H SF 0.1 |
| tpcds | 120 | TPC-DS SF 1 |

These are the repository's COUNT join workloads, not the complete TPC-H/TPC-DS
analytical SQL suites. Dates/categories are the same numeric encodings used by
the existing experiments. SQL bag multiplicities and local filters are preserved.

The previous description of STATS as an unverified local snapshot is superseded:
all eight CSVs, the schema and the workload match the official repository byte
for byte. All 146 saved SQL statements and truth labels also match.
See `stats_ceb_verification.json` and `stats_ceb_upstream_tree.json` for hashes.
The November 4 fresh run uses 60-second execution timeouts and three repetitions:

```sh
CARDEST_PRICE_PG_DSN='dbname=postgres host=/tmp port=55432' multidataset_study/bc-env/bin/python full_scale_benchmark/run.py --datasets stats --methods ours factorjoin bayescard duckdb deepdb flat sumrdf price wanderjoin lpbound --output full_scale_benchmark/results/stats_ceb_20261104 --repeats 3 --execution-repeats 3 --query-timeout 60 --job-timeout 3600
```

Use a new output directory when repeating this command. Start the isolated
PostgreSQL instance for PRICE as described above. The estimator jobs run serially.

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/verify_stats_ceb.py
multidataset_study/bc-env/bin/python full_scale_benchmark/report_stats_ceb.py full_scale_benchmark/results/stats_ceb_20261104
```

This report uses average E2E milliseconds and matched per-query speed-up
statistics. The fresh run completed all 146 executions for ours, FactorJoin,
DuckDB, PRICE, Wander Join and LpBound. BayesCard completed 131, DeepDB 52 and
SumRDF two. FLAT remains unavailable. DeepDB's completed worker required
termination during CPU-intensive teardown; the saved results and measured
timings precede this cleanup, as recorded in its `shutdown_note.json`.

## Metrics and fairness

- **Estimation latency:** one warmup, then median of three online calls. Includes
  query serialization/parsing, query-specific inference preparation and
  evaluation; excludes model load. No answer cache. DuckDB includes EXPLAIN
  planning. PRICE includes PostgreSQL EXPLAIN, feature construction and neural
  inference. Our native session retains its normal encoded-column cache, whose
  bytes are reported separately.
- **Preprocessing:** partition/profile/sample construction for ours; binning and
  BN training for FactorJoin; relationship sampling and learning for pairwise
  BayesCard/DeepDB; retained statistics/index construction for the other methods.
  Shared source ingestion is excluded. For C++, report the first construction from the native stage log; its later warm repetition is retained separately, not used as the headline preprocessing time. Adapter build wall time is also retained.
  DuckDB's full preprocessing is reported as unavailable (raw logs retain ANALYZE timing): automatically collected load-time column
  statistics cannot be isolated and this must not be presented as its full cost.
- **State size:** serialized state bytes, with the representation labeled. This
  is not equal resident memory. RSS deltas are diagnostic and may include
  allocator effects and intermediate data. DuckDB isolated statistics size is
  unavailable. PRICE includes checkpoint and exported PostgreSQL statistics,
  not full server/catalog overhead. Wander Join charges full columns and indexes.
  LpBound inference connects to a database containing only retained statistics;
  the source/build database is separated. Its reported size is compressed
  statistics tables plus schema, not the DuckDB file or its buffer cache.
- **End-to-end:** a common left-deep dynamic-programming optimizer asks each
  estimator for connected-subquery cardinalities and minimizes the sum of
  intermediate cardinalities. A declared unsupported candidate (including a
  missing trained relationship) is excluded from search; other estimator errors
  still fail execution. No fallback estimate is substituted. The report retains
  every unsupported candidate and its cost in planning time. Consequently,
  available search spaces can differ by estimator capability. DuckDB runs an explicitly nested join order with
  `join_order` and `build_side_probe_side` disabled. Reported total includes search,
  estimation and execution; successful counts are checked. This is a simplified
  shared optimizer experiment, not a native DBMS cost-model integration. Planning
  and execution components, chosen order and SQL are retained separately.
- **Accuracy:** max(max(estimate,1)/max(truth,1), inverse); median, P95 and false
  zero counts. Coverage is essential: partial medians are not directly comparable.

Our workload-aware profile construction uses the existing even-index query
filter split. No true cardinality is used in training or plan selection. The
reported all-query results include this training half; they are not a held-out
accuracy evaluation. A paper must report disjoint workload splits and multiple
seeds, tune model budgets fairly, measure resident state in isolation, audit
physical plans, and rerun timings without competing jobs.

## Baseline implementations and adaptations

| Method | Implementation/configuration | Important limitation |
|---|---|---|
| Ours | Eigen C++; K=64, rank=16, 8192 sampled rows/table, workload-block sampling | Fixed pilot configuration; input/serialization overhead reported separately |
| FactorJoin | Upstream greedy 200 bins, two-dimensional BN factors | Maximum two query join keys per table in this artifact; all schema key-pair modes constructed by adapter |
| BayesCard | Upstream Chow–Liu BNs and inference, pairwise join ensemble | Adapted ensemble, 100k samples/relationship; no RDC ensemble selection; FK-to-FK queries without a trained direct relationship can fail |
| DeepDB | Upstream SPNs and inference, pairwise ensemble, RDC threshold .3 | Same pairwise schema/coverage limitation; not authors' tuned full ensemble |
| DuckDB | Native optimizer estimates, DuckDB 1.4.5 | Stats-only memory and automatic load-time stats cost unavailable |
| FLAT | Capability gate for public wuziniu/FSPN | Full relational ensemble/SQL pipeline unavailable; no estimates fabricated |
| SumRDF | Official Java reasoner and typed/MinHash summary, 20k edge target | Tuple-to-RDF encoding; equality BGP queries only, no range/inequality filters; 6 GiB heap; upstream MinHash random seed is not exposed |
| PRICE | Published checkpoint on CPU; fresh 40-bin/fanout statistics | Data-only categorical policy (<=40 values); PostgreSQL for single-table subplans; no finetuning |
| Wander Join | Reference indexed random-walk implementation, 1000 walks | Not optimized author XDB; fixed walk order, no adaptive optimization |
| LpBound | Upstream Python statistics/LP frontend with native GLOP | Not paper's accelerated C++ frontend; 64-bit numeric predicate adapter; Berge-acyclic queries only; bounds used directly as estimates |

Identifiers are mapped reversibly for legacy parsers. Equivalent equality trees
use a declared primary key when present; this does not insert absent tables.
Verified unique roles define PK relationships. BayesCard/DeepDB whole-frame
pickle intermediates replace HDF5 without changing frame contents. FactorJoin
compatibility repairs cover its pomegranate API, small-domain bin return type,
non-null bin zero, empty-support join factors, and all-PK bin groups. LpBound histogram storage is widened to BIGINT/DOUBLE, and its numeric predicate renderer accepts floating values without rounding them. PRICE returns zero for filters outside stored column min/max bounds instead of failing its feature-range assertion. Additional
pairwise mode tables apply its existing two-key bucket construction to each
schema key pair. Two missing `range()` calls in the upstream FactorJoin tensor contraction are repaired at import time. Source repositories remain unchanged; patches live in adapters.
These adaptations and incomplete configurations must be identified in a paper;
the results do not establish superiority over the fully tuned original systems.

`test_contract.py` checks bag multiplicity, zero-result sampling, SQL mapping,
and the persistent native interface. The online native session also reproduces all 438 saved Python block-estimator fixtures across three seeds (maximum relative discrepancy below 6e-15). Per-job JSON/logs retain failures and
coverage; `sources.json` and `environment.json` record provenance.

## Corrected inference-policy runs

`deepdb_uncached_20261103` reuses trained SPNs but disables the upstream
cross-query expectation-answer cache, resets the ten-start variant-selection
seed to 17 per call, and disables the optional incoming-multiplier optimization
that requests features absent from some pairwise models. These are explicit
inference configuration changes; equality with older cached/random-start
predictions is **not** claimed. The checkpoint hash, previous prediction when
changed, and new repeated predictions are retained. Use
`replay_learned.py --methods deepdb --allow-inference-policy-change --output ...`
when migrating an older run; omit that flag when checking unchanged policies.

`fj_membership_20261103` uses exact bounded-integer lookup for the binning
module's set-membership tests, falling back to the original NumPy implementation
outside that domain. This preserves masks, bin assignments and training input;
it is an optimized FactorJoin adapter, not the unmodified artifact's timing.
The original full-IMDb 900-second attempt is preserved as a timeout.

## Optimizer subquery semantics

Join-key bindings that have no equality partner inside a candidate subquery are
removed from its intermediate representation. This preserves SQL COUNT semantics:
a column used only by a later join must not exclude NULL rows from an earlier
single-table count. `null_safe_20261103` reruns the C++ and Wander Join pipelines;
`sumrdf_null_safe_20261103` reruns applicable SumRDF cases. The SQL emitted for the
other baseline adapters is unchanged by this representation correction.

The upstream LpBound solver yields an unbounded objective for singleton queries.
For optimizer base cases the adapter therefore uses exact stored table size as
a conservative upper bound, with stored domain checks proving zero where
possible. It does not substitute DuckDB estimates. This can be loose for filtered
single-table subplans; the multi-table LpBound estimates are unchanged and are
checked against the saved run on reload. `lp_finite_v2_20261103` reports this policy.
The small base-count metadata file is included in its stored-state size.

To regenerate the consolidated report with all corrected runs:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/refresh_report.py
```

The ordered evidence sources are listed in `results/report_inputs.json`.

## Manuscript tables

`write_paper_results.py` selects the validated November 5 original-pipeline
runs explicitly (including the corrected LpBound run, both DeepDB variants,
original XDB on all datasets, and rebuilt-statistics PRICE accuracy on STATS).
Selection is based on fidelity and coverage, not the best observed error or
latency. It generates seven five-metric tables, seven paired E2E speed-up tables,
and seven held-out accuracy tables. Earlier adapted results fill otherwise
missing method/dataset combinations directly in the dataset tables, marked
with a dagger and a special note. Each row keeps its original source metrics
and coverage; no cross-cohort speed-ups are computed. Cases with no successful
earlier estimates retain their coverage/artifact limitation.

`results/paper_table_sources.json` records the selection policy and each row's
track, source path and SHA-256 under `records`. The historical evidence list
`results/report_inputs.json` supplies the explicitly labelled adapted fallback cohort.

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/write_paper_results.py
tmp/pdfs/tectonic -X compile output/pdf/block_point_estimation.tex --outdir output/pdf
```

Protocol and discussion prose are in `output/pdf/block_point_experiment_protocol.tex`
and `output/pdf/block_point_results_discussion.tex`; generated numeric tables are
in `output/pdf/block_point_baseline_results.tex`. Rebuilding these tables does
not rerun experiments. The main speed-up tables report mean, geometric mean, median, P95 and P99. Average E2E uses only queries with all repetitions successful.

The FactorJoin row evaluates `Bound_ensemble.get_cardinality_bound_one`; the JoinHist-with-Conditional ablation is not separately evaluated.

## C++ partition ablation

`partition_ablation.py` runs frequency, plain spectral (rank 16), degree-preserving
spectral (rank 16), heavy-key-protected spectral (rank 16), and plain higher-rank
spectral (rank 32). The last two do not append the raw degree coordinates.
All runs use K=64, 8192 rows/table, workload-block sampling and seed 17.
They run serially, rotating strategy order across datasets. Use a fresh output
directory; existing evidence is never overwritten.

```sh
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release -DCARDEST_FETCH_EIGEN=ON
cmake --build cpp/build --parallel 4
ctest --test-dir cpp/build --output-on-failure
multidataset_study/bc-env/bin/python full_scale_benchmark/partition_ablation.py \
  --output full_scale_benchmark/results/partition_ablation_20261106
multidataset_study/bc-env/bin/python full_scale_benchmark/report_partition_ablation.py \
  --input full_scale_benchmark/results/partition_ablation_20261106 \
  --tex output/pdf/block_point_partition_ablation.tex
tmp/pdfs/tectonic -X compile output/pdf/block_point_estimation.tex --outdir output/pdf
```

An installed Eigen can instead be supplied with `CARDEST_EIGEN_INCLUDE_DIR`.
To evaluate a subset, pass e.g. `--datasets financial stats`; to obtain repeated
E2E measurements, pass `--execution-repeats 3`. The recorded preliminary run
uses one E2E repetition/query, three CE calls after warmup, and a 60-second
execution timeout. Each worker uses `--preprocess-repeats 0`: one native build
and no extra warmed build. Primary preprocessing is full adapter wall time;
native stage timings are also retained. Shared executor ingestion is excluded.
The state metric is serialized synopsis bytes, not peak process memory.

Results, commands and logs are retained below the output directory; `report.md`
contains five-metric tables and `summary.json` includes paired E2E ratio
quantiles, held-out accuracy, native stage timings, and source SHA-256 hashes.
The paper adds seven dataset sections with five-metric, paired-speed-up, and
native-time/held-out-accuracy/cache tables. Protocol and discussion are in
`output/pdf/block_point_partition_protocol.tex` and
`output/pdf/block_point_partition_discussion.tex`.
Partition-dependent strata mean that sampled rows may differ despite identical
sampling policy and budget. This is a pipeline ablation, not fixed-sample error
isolation. Exact retained byte equality is checked from measured results.

## Sampling without workload predicates

`sampling_ablation.py` compares workload-block, block-only, and uniform sampling
with the same native partition and inference implementation. Block-only retains
square-root stratum allocation; uniform draws uniformly without replacement
from each table. Both blind policies receive an empty training-filter list.
Every run uses at most 8192 sampled rows/table and K=64. The default
`degree_preserved` partition is checked at seeds 17, 23, and 41; the other four
partitions are checked at seed 17 against the archived workload-aware run.

```sh
cmake --build cpp/build --target cardest_preprocess_benchmark --parallel 4
multidataset_study/bc-env/bin/python full_scale_benchmark/sampling_ablation.py \
  --output full_scale_benchmark/results/sampling_ablation_20261106
multidataset_study/bc-env/bin/python full_scale_benchmark/report_sampling_ablation.py \
  --input full_scale_benchmark/results/sampling_ablation_20261106
```

The runner preserves synopses, query results, timings, logs, and commands, but
removes its own transient `source.bin` after successful runs to avoid retaining
multiple full database copies. Use a new output directory for a new run.
The report verifies byte-identical partition sections across sampling policies
and seeds, identical serialized state sizes, identical query workloads, and
prediction parity for the default seed-17 workload-aware rerun. Reported
three-seed distributions pool query/seed observations with equal weights.
Odd-index query accuracy is reported separately; shared templates may remain.
This experiment focuses on q-error and does not rerun query execution.

For an individual worker use `run_one.py DATASET ours --sampling-strategy block`
(or `uniform` / `workload_block`) with the usual output and partition options.

## Five-metric comparison with block-only sampling

The block-only comparison keeps degree-preserving spectral partitions, K=64,
8192 rows/table and seed 17, but supplies no workload predicates to sampling.
It reruns all five metrics for ours using the same external optimizer and
DuckDB execution protocol. Baseline numbers are reused from the manuscript's
explicit source manifest, including marked older adaptations where necessary.

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/block_only_comparison.py \
  --output full_scale_benchmark/results/block_only_comparison_20261106
multidataset_study/bc-env/bin/python full_scale_benchmark/report_block_only_comparison.py \
  --input full_scale_benchmark/results/block_only_comparison_20261106
```

Use a fresh output directory for another execution. `report.md` contains all
seven tables, with median CE latency, full preprocessing, serialized state,
q50/q95, average successful-query E2E and CE/E2E coverage. `table_sources.json`
records exact sources and hashes. The generator verifies estimate parity with
the CE-only sampling ablation and query/ground-truth agreement for baseline
rows. Historical timing cohorts differ; the report does not compute new
cross-cohort speed-ups or replace the manuscript's workload-aware results.

## IMDb/JOB-light sampling-budget sweep

`imdb_budget_sweep.py` keeps degree-preserving spectral partitions fixed and
uses block-only sampling. It compares caps of 8192, 10240, 12288 and 16384 rows
per table, plus adaptive caps of 12288 or 16384 for tables with more than four
million source rows. The other three tables retain 8192 samples. This rule
uses table populations, not observed query errors. Samples at different caps
are not nested: the budget also affects stratum allocation and coarsening.

```sh
cmake --build cpp/build --parallel 4
multidataset_study/bc-env/bin/python full_scale_benchmark/imdb_budget_sweep.py \
  --output full_scale_benchmark/results/imdb_budget_sweep_20261106
multidataset_study/bc-env/bin/python full_scale_benchmark/report_imdb_budget_sweep.py \
  --input full_scale_benchmark/results/imdb_budget_sweep_20261106
```

Use a new output directory to repeat. Seed 17 measures all five metrics;
seeds 23 and 41 repeat accuracy without query execution. The report audits
identical partitions and workloads, actual sample counts, population-weight
sums, and prediction parity with the prior 8192-row run. Baselines retain
their existing provenance and coverage notes. Timings from different runs
should not be interpreted as evidence of small performance improvements.

For custom allocations, pass `--rows-per-table 8192` and repeated overrides
such as `--table-sample-rows cast_info=16384` to `run_one.py`. The native
`cardest_preprocess_benchmark` CLI accepts the same configuration positionally:
`input.bin output.bin repeats seed partition_strategy sampling_strategy rows_per_table [table=rows ...]`.
Tables smaller than their cap are retained in full; overrides must name a
source table and have a positive budget. Existing invocations still default
to 8192 rows per table.

## Fixed-stratum nested sampling

`nested_sampling_sweep.py` compares the unchanged `block` sampler with
`nested_block` on full IMDb/JOB-light. Both use C++ degree-preserving spectral
partitions. The protocol fixes ten seeds and four budgets (8192, 10240, 12288,
16384 rows/table), for 80 accuracy-only runs; E2E execution is skipped.

```sh
cmake --build cpp/build --parallel 4
ctest --test-dir cpp/build --output-on-failure
multidataset_study/bc-env/bin/python full_scale_benchmark/nested_sampling_sweep.py \
  --output full_scale_benchmark/results/nested_sampling_20261106
multidataset_study/bc-env/bin/python full_scale_benchmark/report_nested_sampling.py \
  --input full_scale_benchmark/results/nested_sampling_20261106
```

Use a fresh output directory for a new run. `nested_block` freezes strata at
the 8192-row anchor and exactly reproduces that anchor's ordinary sample.
For higher budgets, it adds allocation seats monotonically using priority
`sqrt(stratum_population)/(current_allocation+1)`, with deterministic ties.
Within each stratum it continues the anchor's partial Fisher–Yates shuffle
using a separate deterministic extension stream. Thus every sampled source
row remains selected at higher budgets, without replacement. Its weight
changes to `stratum_population/current_allocation`. A uniform anchor subset
extended uniformly from the remaining rows is a uniform subset at each size;
nesting changes coupling across budgets, not the inclusion-probability formula.
This does not guarantee monotonic q-error for a nonlinear join estimator.

The native benchmark writes `synopsis.bin.audit.tsv` with source-row indices,
stratum populations, and allocations. These diagnostics are outside the
inference synopsis and excluded from its storage size. The report checks
nesting within strata, weights, anchor parity, unchanged prior predictions,
identical partitions/workloads, and equal synopsis bytes at each budget.
It reports pooled q-errors, per-seed distributions, rare-filter coverage and
paired geometric-mean ratios with seed-bootstrap intervals. Intervals concern
sampling-seed variation for this fixed query set, not unseen workloads.

For a single run use `run_one.py imdb_full ours --sampling-strategy nested_block
--rows-per-table 16384` with the usual output options. Budgets below the fixed
8192-row anchor are rejected, except that smaller source tables use a census.

## Original IMDb pipelines for FactorJoin and LpBound

Completed results are in
[`results/imdb_original_comparison_20261109/report.md`](results/imdb_original_comparison_20261109/report.md),
with source hashes in `table_sources.json` and per-query ratios in `speedups.json`.
These original-pipeline IMDb rows supersede the older adapted FactorJoin and
LpBound IMDb rows for new comparisons. Historical reports and the manuscript
have not been silently rewritten.

The November 9 reproduction uses full rows of the six JOB-light IMDb tables and
the common 70 queries. FactorJoin follows its documented `imdb-light` CLI:
`fixed_start_key`, 200 bins, two-dimensional distributions, `--get_bin_means`,
and the upstream default seed 0. An isolated pinned export changes only the
input reader from a pipe-separated headered export to the original IMDb CSV
format (comma-separated, headerless, backslash-escaped). The original schema,
column projection, string conversions, binning, learning and inference remain.
The manifest records the patch and hashes. Original CLI error quantiles are
checked against the online wrapper.

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/prepare_factorjoin_imdb.py \
  --output full_scale_benchmark/results/factorjoin_original_imdb_20261109
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_imdb_original_comparison.py \
  --factorjoin-artifact full_scale_benchmark/results/factorjoin_original_imdb_20261109 \
  --lpbound-artifact full_scale_benchmark/results/lpbound_original_imdb_20261109 \
  --output full_scale_benchmark/results/imdb_original_comparison_20261109
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_imdb_original_comparison.py \
  --input full_scale_benchmark/results/imdb_original_comparison_20261109 \
  --factorjoin-artifact full_scale_benchmark/results/factorjoin_original_imdb_20261109 \
  --lpbound-artifact full_scale_benchmark/results/lpbound_original_imdb_20261109
```

Use fresh output directories for new measurements. The comparison runner can
also be launched while FactorJoin is training: it waits for successful CLI
inference before starting any timed jobs. It builds LpBound with the original
JOB-light schema and 5000 MCVs, 128 histogram buckets, and p_max=10. Its bundled
queries must match the common workload before preprocessing starts. Original
statistics are copied into a deployment database without source tables; all
70 estimates must match the original full build database. Retained storage
includes that deployment database, singleton table counts, and schema metadata.

Online LpBound time includes SQL serialization, IPC, the original Python
statistics/LP frontend and OR-Tools solving. The original native HiGHS driver
is separately validated on the same exported LPs; its LP-only time excludes
frontend work and must not replace end-to-end inference latency. Stored table
counts supply conservative bounds for singleton optimizer subplans. CPU and
memory limits are resource settings, not changes to the estimator equations.

Ours is rerun with C++ degree-preserving spectral partitions and block-only
8192-row samples. Each fresh method uses three E2E executions per query with
the shared external optimizer and DuckDB, not the papers' native PostgreSQL
integrations. Remaining baseline rows in the report use explicitly identified
historical results; they are not claimed to have been rerun by this command.

## Exact conditional block counts (IMDb / JOB-light)

`--sampling-strategy conditional` is an opt-in C++ filtered-count backend. It
builds exact sparse counts indexed by the join-key block and the **joint tuple
of all retained non-key attributes**, then uses the existing block estimator.
For this benchmark these include keyword, role and info-type counts; joint
company ID/type counts; and joint title kind/year counts. There is no query
predicate or query-answer input to summary construction. The source projection
is still the common six-table JOB-light projection, not the full JOB schema.

Categorical equality on the leading tuple attribute uses binary search.
Non-leading attributes with at most 256 distinct values receive exact marginal
count tables; this data-only rule avoids scanning the joint company dictionary
for a company-type-only filter. Joint predicates still use joint counts, never
a product of marginal selectivities. NULLs and duplicate row multiplicities are
preserved, including NULL join keys in singleton optimizer subqueries.

The backend retains an ordinary block-only sample (8192 rows/table) for
unsupported predicates/bindings. Initial summaries support integral attributes
and one join-key role per table; real-valued attributes, join-key predicates,
and larger scopes fall back to the sample. Exact local counts do not remove
within-block join approximation error. This is an opt-in experiment; the
existing default sampler is unchanged.

Deployment retains only key assignments needed by fallback samples, while
preserving **full-domain distinct-key block sizes**. The V2 text synopsis records
that maps are partial; its `.counts` sidecar contains fixed-width little-endian
joint counts and marginal indexes. Both files are charged to storage. Full
source tables, full preprocessing maps, and audit sidecars are not inference
state. The adapter rejects a deployment exceeding the existing IMDb synopsis
budget of 31,766,321 bytes; it does not silently change budgets or select
summaries using evaluation errors. This initial backend does not yet implement
an automatic summary-selection policy for an oversized database.

```sh
cmake --build cpp/build --config Release -j 6
ctest --test-dir cpp/build -C Release --output-on-failure
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_conditional_counts.py \
  --output full_scale_benchmark/results/conditional_counts_new
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/validate_conditional_counts.py \
  --run full_scale_benchmark/results/conditional_counts_new/conditional/imdb_full/ours \
  --reference full_scale_benchmark/results/conditional_counts_new/block/imdb_full/ours
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_conditional_counts.py \
  --input full_scale_benchmark/results/conditional_counts_new
```

The runner measures conditional counts, block-only samples, and workload-aware
samples serially with three E2E repetitions per query. The validator checks every
stored joint count against an independent DuckDB GROUP BY over the full source,
then checks C++ inference against an independent NumPy factor contraction for
all queries and optimizer subsets. The report presents all 70 queries and the
35 odd-index held-out queries separately, with all five metrics, coverage, and
paired geometric-mean/median/p95 E2E speed-ups. Baseline rows come from the
previous original-pipeline comparison and retain their provenance and caveats.

For a timing comparison less sensitive to machine-load drift, reuse the three
saved states in an interleaved run (the completed November 9 experiment uses
this as its primary timing cohort):

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/interleave_conditional_counts.py \
  --input full_scale_benchmark/results/conditional_counts_20261109
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_conditional_counts.py \
  --input full_scale_benchmark/results/conditional_counts_20261109
```

The method order rotates per query and repetition; all queries remain included.
Build costs are reused from the saved build measurements, rather than presented
as new training runs. `serial_report.md` retains the preceding noisy timing
cohort. The interleaved runner accepts the summary run in `conditional_indexed` or
`conditional`, and the sample runs in `block` and `workload_block`. Use a fresh
experiment root when repeating the experiment; existing results are not overwritten.

## Conditional counts on all other datasets, with and without a cap

The `conditional_budget` backend enforces each dataset's previous block-only
serialized-synopsis cap. It uses a packed, little-endian deployment format with
bit-packed validity masks and partial key maps. Samples, weights, partitions,
and full-domain block sizes are unchanged. Candidates are ordered by their
serialized bytes per source row, using no queries or errors. If a complete joint
summary does not fit, the allocator tries exact marginal tables for attributes
with at most 256 distinct values. Multiple predicates on one such attribute
remain exact; conjunctions across attributes use samples unless a joint summary
is retained. Summary coverage is reported separately from query coverage.

`conditional_unlimited` uses the same packed format but retains every supported
joint summary, without applying a byte cap. This does **not** remove the current
one-join-role/integral-attribute restriction; unsupported tables still use
samples. Storage includes the samples, partial maps, counts and marginal indexes.
Additional runtime encoded-column cache bytes are reported separately. Neither
figure is peak preprocessing RAM.

```sh
cmake --build cpp/build --config Release -j 6
ctest --test-dir cpp/build -C Release --output-on-failure
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_conditional_datasets.py \
  --output full_scale_benchmark/results/conditional_other_new/evaluation
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_conditional_datasets.py \
  --output full_scale_benchmark/results/conditional_other_new/uncapped_evaluation \
  --uncapped --reference full_scale_benchmark/results/conditional_other_new/evaluation
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_conditional_datasets.py \
  --input full_scale_benchmark/results/conditional_other_new
```

These commands evaluate all 146 STATS-CEB, 70 IMDb 1%, 106 Financial, 53 TPC-H
SF0.01, 53 TPC-H SF0.1, and 120 TPC-DS SF1 COUNT-join queries. Each dataset runs in
its own process. The capped run interleaves block-only and conditional inference
and E2E, with three repetitions. The uncapped run is a subsequent timing cohort.
Prior baseline configurations are retained as requested; the report marks
models over the dataset cap and identifies older adaptations. E2E speed-ups use
identical successfully executed queries, with the matched count shown.

Before timing, all retained summaries are checked against full-data SQL
aggregates. Independent NumPy inference verifies distinct connected optimizer
subqueries and confirms which factors actually use summaries. Packed state is
checked for unchanged fallback rows, weights, key assignments and block sizes.
Fresh block-only predictions must match the previous full-workload results.

### Regenerate the three-variant manuscript tables

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/write_conditional_paper.py
```

This verifies recorded source hashes and SQL/truth alignment, then updates
`output/pdf/block_point_baseline_results.tex` for all seven datasets. Tables
include C++ block-only sampling, workload-aware sampling, and capped conditional
counts, with all baseline coverage and over-budget flags. E2E tables show
CC-focused paired speed-ups; the JSON manifest also retains ratios relative to
each of the three variants. Source paths and
per-query ratios are retained in `results/conditional_paper_sources.json`.
It uses existing measurements; it does not rerun or retune the estimators.

### Original BayesCard STATS-CEB pipeline (November 10)

The authors' `advanced` branch contains `Testing/stats_training.ipynb` and
`Testing/stats_inference.ipynb`; the master-branch CLI is not the STATS pipeline.
Use an isolated export of commit `9a0b6abf3041cd43dc7db22353993287344496f3` under
an artifact directory's `source/` (the recorded run is
`results/bayescard_stats_original_20261110`). From the repository root:

```sh
# Export once into a NEW artifact directory; leave the existing evidence intact.
mkdir -p full_scale_benchmark/results/bayescard_stats_new/source
git -C multidataset_study/BayesCard archive 9a0b6abf3041cd43dc7db22353993287344496f3 | tar -x -C full_scale_benchmark/results/bayescard_stats_new/source

PYTHONHASHSEED=0 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/bayescard_stats_build.py --artifact full_scale_benchmark/results/bayescard_stats_new --stage prepare
PYTHONHASHSEED=0 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/bayescard_stats_build.py --artifact full_scale_benchmark/results/bayescard_stats_new --stage train --isolated-table-sets
PYTHONHASHSEED=0 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/bayescard_stats.py --artifact full_scale_benchmark/results/bayescard_stats_new --output full_scale_benchmark/results/bayescard_stats_new/final --isolated-table-sets
PYTHONHASHSEED=0 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/validate_bayescard_stats.py --artifact full_scale_benchmark/results/bayescard_stats_new --result full_scale_benchmark/results/bayescard_stats_new/final/stats/bayescard/result.json
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_bayescard_stats.py --artifact full_scale_benchmark/results/bayescard_stats_new
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/write_conditional_paper.py
```

Run stages sequentially, without concurrent benchmarks. The pipeline trains all
11 original relationship models with the notebook's ten-million-row join cap,
200,000-row Chow–Liu structure sample and exact-jit inference. Data transport
converts timestamps to the upstream seconds-since-2010-07-19 representation.
`--isolated-table-sets` passes a fresh set to each original constructor to avoid
its shared mutable default; it does not patch upstream source or replace its
models. The literal notebook run is retained separately in the recorded artifact.

The online wrapper uses upstream parser/planner/inference bytecode, with loaded
model IO cached. It expresses FK–FK joins through the declared PK only after
verifying uniqueness and referential inclusion on the source data. No estimates
or compiled queries are cached. Validation compares against the original
file-based notebook entry point and checks all full-query counts in SQL.
The report selects a hash-verified STATS BayesCard override in
`results/paper_source_overrides.json`; other method/dataset sources are retained.

### Original RDC-based DeepDB on STATS-CEB (146 queries)

The public DeepDB artifact does not include a STATS schema or published STATS
experiment. `reproduction/deepdb_stats_schema.py` supplies the benchmark's eight
tables and eleven PK/FK relationships to the original preprocessing, RDC ensemble
selection and RSPN learner. Settings follow the original JOB-light README:
`ensemble_budget_factor=5`, at most three joins, 10,000 RDC samples, 10,000 candidate
ensembles, sample limits `[10000000,10000000,1000000,1000000,1000000]`, and
post-sampling factors `[10,10,5,1,1]`. No workload-based configuration tuning is used.

Export pinned commit `655ada13a043a4226a239b0c0a65bcdefef87a02` from
`vendor/DeepDB` into a new artifact's `source/` directory; initialize its
`manifest.json` with `{"method":"DeepDB","stages":[]}`. Apply the narrow pandas
compatibility fix with:

```sh
python3 full_scale_benchmark/reproduction/deepdb_stats_compat.py "$ARTIFACT"
```

Run the following stages separately, replacing `$ARTIFACT` with the artifact
path. Use the legacy environment `multidataset_study/bc-env/bin/python`:

```sh
python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/deepdb_stats_build.py \
  --artifact "$ARTIFACT" --stage prepare

python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/deepdb_stats_build.py \
  --artifact "$ARTIFACT" --stage rdc_samples

python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/deepdb_stats_build.py \
  --artifact "$ARTIFACT" --stage train

python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/interleave_deepdb_stats.py \
  --artifact "$ARTIFACT"

python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/validate_deepdb_stats.py \
  --artifact "$ARTIFACT" --result "$ARTIFACT/final/stats/deepdb/result.json"

multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/report_deepdb_stats.py --artifact "$ARTIFACT"
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/write_conditional_paper.py
```

`deepdb_exclusive.py` uses the same `results/benchmark_machine.lock` as the PRICE
chat, limits numeric-library threads, and logs exclusive windows. PRICE work must
also hold this lock, including compilation and database loading. This prevents
these two experiments from overlapping; it cannot prevent unrelated user apps
from using the machine. The interleaved experiment rotates all four methods,
measures three CE and three E2E repetitions, checks unchanged C++ predictions,
and uses the common DuckDB optimizer experiment with a 60-second execution limit.
Its saved C++ states are selected from `results/conditional_paper_sources.json`;
C++ build metrics remain attributed to their original construction runs.

Disclosed integration changes: header removal and timestamps represented as
seconds since 2010-07-19; exact training COUNT queries executed by DuckDB instead
of PostgreSQL; two sample-merge branches clear only an ambiguous left index name
for modern pandas. The original estimator algorithms are retained. Direct
foreign-key joins use a primary-key bridge only after exact referential-integrity
checks. Validation compares against the original file evaluator and independently
checks all full-query SQL cardinalities. No answer caching or fallback estimator
is used. The default original interpreted inference is evaluated; no generated
C++ DeepDB inference is silently substituted.

Results, source checks, stage costs and lock windows are retained in
`results/deepdb_stats_original_20261110/`. `report_deepdb_stats.py` writes a report
and source overrides only after validation succeeds. It preserves other methods'
overrides, including BayesCard and PRICE.

The STATS DeepDB validation also audits the original batch evaluator's persistent
expectation cache. Its keys omit the individual learned RSPN identity, so answers
reused across queries can differ from fresh-query inference. Timed calls clear
cross-query expectation answers. The native-file parity check applies that same
policy via a wrapper around the original parser entry point, retaining original
parsing/planning/inference code. Stock cached outputs remain in
`native_predictions_cached.csv`; validation records any prediction differences
and directly traces cross-model cache hits. These cached results are diagnostics,
not the source of the reported fresh-query accuracy or latency.

### Original-source schema transfers (November 12 audit)

The original-source attempts are separate from the historical adapters in
`adapters/learned.py`, `adapters/price.py`, and `adapters/lpbound.py`. The new
entry points call upstream training and inference functions with supplied
schemas and reversible identifier/CSV transport. They do not install the old
binning, tensor, empty-support, attribute-type, numeric-LP, or custom histogram
repairs. A failed original construction remains a recorded failure.

Run one method/dataset in a fresh output directory, under the shared machine
lock (use your configured legacy/statistics Python environments):

```sh
python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/original_transfer.py \
  imdb_1pct deepdb --output full_scale_benchmark/results/my_original_run

python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/lpbound_transfer.py \
  tpch_0.01 --output full_scale_benchmark/results/my_lp_run

python3 full_scale_benchmark/reproduction/deepdb_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/run_price_shared_duckdb.py \
  --datasets imdb_1pct financial tpch_0.01 tpch_0.1 \
  --output full_scale_benchmark/results/my_price_run
```

`original_transfer.py` supports `factorjoin`, `bayescard`, and `deepdb`.
FactorJoin defaults to original greedy/200-bin/two-dimensional training;
`ORIGINAL_FACTORJOIN_BUCKET=fixed_start_key` or `naive` selects existing upstream
alternatives without patching their algorithms. BayesCard transfers its advanced
STATS notebook construction (10-million-row join cap, 200,000-row Chow--Liu
learning) and supplies the fresh `table_set` constructor argument. DeepDB uses
its upstream `naive_every_relationship_ensemble`, with the README's one-million
sample cap, rather than the old custom 100,000-row ensemble. Its database-free
RDC path was attempted separately and failed on an upstream undefined logging
variable; disconnected schemas can also stall the original RDC sampler. Neither
issue is silently repaired. This is a labelled original relationship-strategy
experiment, not an RDC experiment.

PRICE uses published column metadata when available (IMDb, STATS, Financial and
TPC-H) and the original statistics generators. Metadata/source-schema gaps are
recorded, not filled with the previous distinct-count heuristic. The supplied
FSPN artifact still lacks the multi-table FLAT pipeline. SumRDF still requires
relational-to-RDF transport for these SQL datasets; this extension cannot be
removed while preserving the benchmark.

`retime_cpp_matrix.py --output <fresh-directory>` retimes all three selected C++
synopses with three CE/E2E repetitions, asserts prediction parity, and retains
previous measured preprocessing costs. It does not retrain the synopses.
`report_original_matrix.py` selects completed original-source attempts using
configuration priority, not accuracy, and preserves previous rows where no
replacement produced estimates. The dated cohort drivers are resumable records
of this specific audit; use the individual entry points above for a new cohort.

LpBound runs in a persistent Python 3.12 worker using its pinned DuckDB 0.10.1 statistics engine; the common optimizer and query executor stay in the legacy environment with DuckDB 1.4.5. IPC is included in CE timing. Install the harness dependencies in that worker environment with `full_scale_benchmark/reproduction/lp-env/bin/python -m pip install scikit-learn==1.3.2 psutil sqlglot==28.10.1`; the original LpBound dependencies remain pinned.

The existing original RDC DeepDB results on STATS-CEB and full IMDb remain selected as separate rows. New relationship-ensemble runs on those datasets are additional configuration experiments (`deepdb_relationship`), not replacements for an adapted pipeline. On the other five datasets the original relationship strategy replaces the earlier custom pairwise adaptation when it succeeds.

If all 200-bin FactorJoin configurations fail, the audit driver tries original greedy training with `ORIGINAL_FACTORJOIN_BINS` set below the smallest nonempty join-key domain (minimum one). This avoids the failing small-domain branch through an exposed parameter when possible; selection uses domain sizes, never q-error. The exact strategy and bin count are retained in result metadata and manuscript notes.

### Final original-pipeline comparison (November 12)

The completed [seven-dataset report](results/original_matrix_20261112/REPORT.md) includes all five metrics, CE/E2E coverage and paired geometric-mean/median/P95 speed-ups. It replaces 25 adapted method/dataset entries and adds two separately labelled original DeepDB relationship configurations. Existing validated C++ and original baseline results are reused; the redundant C++ retiming is excluded.

The [updated manuscript](../output/pdf/block_point_estimation.pdf) contains the tables and discussion. Final checks verified 75 selected result hashes, 225 speed-up summaries, 618 query instances and the rendered experimental pages. See `results/cc_writeup_validation.json` and `results/original_matrix_20261112/checkpoint.json`. Partial original coverage and the two remaining historical adapted cells are explicit; these are supplied-schema transfers, not claims of reproducing every paper's published dataset-specific experiment.

### BayesCard TPC-H with explicit types

Both TPC-H scales now use the original BayesCard source with a complete
`attr_type` dictionary supplied to `build_from_data`. The numeric order-date
field is declared continuous at both scales; other types retain upstream
inference defaults. This avoids the detector/discretizer threshold mismatch at
SF 0.01 without modifying upstream source. The existing Pandas transport patch
is disabled for this configuration; source validation compares every upstream
Python file with commit `9a0b6abf3041cd43dc7db22353993287344496f3`.
Both runs have 51/53 CE and E2E coverage; zero-based queries 48 and 52 retain
original inference failures. No adapted predictions fill these gaps.

Run each scale sequentially into a fresh directory (three CE and E2E repetitions):

```bash
ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES=1 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/original_transfer.py tpch_0.01 bayescard --output full_scale_benchmark/results/my_explicit_types
ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES=1 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/original_transfer.py tpch_0.1 bayescard --output full_scale_benchmark/results/my_explicit_types
```

Exit code 1 denotes the recorded partial query failures, not failed training.
Validate each result using `reproduction/validate_original_transfer.py <result.json>`.
The selected runs are under `results/original_matrix_20261112/bayescard_explicit_types`.
Their five metrics and matched-query speed-ups replace the previous TPC-H
BayesCard rows. Existing C++ measurements are retained; cross-cohort speed-ups
are descriptive. See [the focused report](results/original_matrix_20261112/bayescard_explicit_types/REPORT.md).

### Original PRICE on TPC-DS SF 1 with supplied metadata

The TPC-DS row now uses original PRICE statistics, features, padding and the
published checkpoint. The repository explicitly requires supplied metadata for
new databases. `reproduction/price_tpcds_metadata.py` declares the canonical
schema: all numeric columns get histograms and semantic categories additionally
get discrete summaries (overlapping lists are supported by PRICE). No query
errors or labels are used to choose these declarations. All 19 copied Python
files match the clean vendor checkout; the original calling sequence is retained.

```bash
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/price_tpcds_metadata.py
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_price_shared_duckdb.py --datasets tpcds --column-metadata full_scale_benchmark/reproduction/metadata/price_tpcds/abbrev_col_type.pkl --output full_scale_benchmark/results/my_price_tpcds
```

Use a fresh output directory and a stopped PostgreSQL cluster; local PostgreSQL
shared-memory allocation may require running outside a restricted sandbox.
The completed run is `results/original_matrix_20261112/price_tpcds_supplied`.
It covers 120/120 CE and E2E queries, with three repetitions and no timeouts.
E2E uses our shared optimizer and DuckDB, with online PostgreSQL estimated
inputs; it is not the native PilotScope/PostgreSQL E2E experiment. Preprocessing
includes conversion, PostgreSQL loading/ANALYZE and four statistics generators.
State includes the published checkpoint, original statistics and exported PG
statistics; checkpoint pretraining time is unknown, not zero. Existing C++
measurements are retained and cross-cohort speed-ups are descriptive.
See [the focused report](results/original_matrix_20261112/price_tpcds_supplied/REPORT.md).

### Equal mapping compaction for Block, WA, and CC

The main manuscript sizes now use the same packed deployment representation for
all three C++ variants. The historical CC budget and chosen count summaries are
retained; the new compact Block size is **not** a newly imposed CC budget.
Timing results are reused, not described as fresh compact-state benchmarks.

To reproduce the storage conversion and verify estimates on saved states:

```sh
cmake --build cpp/build-eigen --target cardest_compact
CARDEST_BUILD_DIR=cpp/build-eigen multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/compact_sampling_states.py --output full_scale_benchmark/results/mapping_compaction_20261117
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/write_conditional_paper.py
```

Use a fresh output directory for a fresh conversion pass; existing completed
state evidence is resumed. Set `paths.mapping_compaction` in the reproduction
configuration to that run's `comparison.json` before regenerating tables.
The input selection is snapshotted, source results are hash-checked, and source
fixtures supply every declared join-key role without loading the database.
The native tool preserves samples, weights, NULL masks, full-domain block sizes,
and conditional counts. Validation compares all full queries and distinct
connected subqueries before/after conversion. It performs no query execution,
partition fitting, sampling, or baseline retraining. State bytes include both
packed files and their headers. Conversion time is measured separately from
historical preprocessing and excludes file I/O and validation.

The portable C++ API is `compact_sample_mappings(synopsis, domains)`; the CLI is
`cardest_compact INPUT ROLES.txt OUTPUT`. Supply the complete domain-role schema,
not just roles appearing in a particular evaluation workload. The output is a
packed synopsis plus `.counts` sidecar.

### DeepDB: both original ensemble constructions

`reproduction/run_deepdb_configurations.py` runs missing RDC configurations
serially and checkpoints each attempt. The seven completed original
relationship ensembles and completed STATS/full-IMDb RDC experiments are reused.
RDC uses the published budget-five/max-three-join settings, original HDF/RDC
preparation and original inference. The database-count callback executes the
original COUNT SQL in DuckDB; the upstream normalization mismatch is retained.
No learned model or prediction is replaced by another configuration's output.

The projected TPC-H schema has two disconnected components. Its original
whole-schema RDC sampler does not terminate. `deepdb_rdc_transfer.py` now runs
independent unchanged pipelines per component, then dispatches each query to
its component. This is a disclosed schema wrapper, not a sampler repair.

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_deepdb_configurations.py
# Fresh component-aware replacement for the preserved interrupted SF .01 attempt:
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/deepdb_rdc_transfer.py tpch_0.01 --output full_scale_benchmark/results/deepdb_configurations_20261117/rdc_components
# After all workers finish, validate each new result separately:
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/validate_deepdb_rdc_transfer.py full_scale_benchmark/results/deepdb_configurations_20261117/rdc/imdb_1pct/deepdb/result.json
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_deepdb_configurations.py
```

Validation checks pinned source files (allowing only the existing pandas
index-name compatibility edit), stored populations against the actual original
training COUNT results, and transported query counts against canonical truths.
Run validation after measurements, not concurrently. The focused report is
`results/deepdb_configurations_20261117/REPORT.md`. Construction strategy and
interpreted/generated-C++ inference are separate labels; the configuration
comparison uses interpreted inference throughout, while retaining the extra
full-IMDb C++ result in the main tables.

Final status of this cohort: 13 completed construction/dataset pairs and one
resource-limited TPC-DS RDC attempt. The first RDC training sample reached an
observed 81.8G `vmmap` footprint on the 24 GB host and was stopped; its selected
`attempt_result.json` has no invented inference metrics. Four new successful
RDC runs cover all 282 queries, with full CE/E2E coverage. Both strategies remain
separate rows in the write-up and paper. The worker shutdown workaround is an
opt-in harness exit **after** final result persistence and pool cleanup; it does
not change training, inference, or timing boundaries. No benchmark is active.

### Independent FLAT reconstruction (2026-11-17)

The original multi-table FLAT artifact remains unavailable. A separately labelled,
paper-based reconstruction is implemented in `adapters/flat_reimplementation.py`
and has its own resumable runner:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_flat_reimplementation.py --output full_scale_benchmark/results/flat_reimplementation_20261117_final
```

This runs all seven datasets serially, trains 100,000-row models, saves individual
model checkpoints, and saves three CE measurements and three execution attempts
per supported query. Repeating the command resumes completed models and saved
measurement prefixes. Use the benchmark machine lock / `RESUME.sh` for timed runs.
Accuracy uses the median estimate before computing q-error. The method is labelled
`flat_reimplementation`, never substituted for original FLAT. The original `flat`
capability gate remains appropriate for the unavailable author pipeline.

Read `results/flat_reimplementation_20261117_final/DESIGN.md` before comparing
results: this reconstruction uses fully merged structural-template groups, bounded
FSPN/conditional grids, and sparse empirical histograms. Its results do not
establish parity with the authors' FLAT implementation or published timings.

A second, correlation-grouped reconstruction implements the paper's multi-group
probability combination (Eq. 1), with independent SQL/message and probability
checks:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_flat_reimplementation_grouped.py --output full_scale_benchmark/results/flat_grouped_reimplementation_20261117
```

The fully merged run is an ablation. Both variants are experimental reconstructions;
large discrepancies with archived author estimates must be disclosed. Passing
semantic/execution tests does not certify original-FLAT reproduction. Neither
variant is selected as original FLAT in the manuscript's evidence configuration.
# Historical partition strategies inside the native estimator

See [the protocol and implementation definitions](HISTORICAL_PARTITIONS.md) for
the 12-strategy, seven-dataset comparison of q-error, CE latency, partition build
time and packed synopsis size. MHIST/STHoles profile-space and RDF-to-relational
transfers are explicitly labelled adaptations. The comparison fixes uniform
sample rows to isolate partition choice; it does not replace the existing
workload-stratified deployment measurements.

