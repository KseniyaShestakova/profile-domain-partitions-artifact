# Frozen clean-paper server reproduction

Target: `output/pdf/profile_partitions_clean.pdf`, SHA-256 recorded in
`manifest.json`. This is **not** the latest evolving write-up selection.
No cloud resource is created by these scripts.

## Scope

- `main`: 73 displayed method/dataset rows across seven datasets, 618 queries.
  Includes C++ Block/WA/CC, FactorJoin, BayesCard, DuckDB, PRICE, XDB Wander Join,
  LpBound, relationship DeepDB, STATS RDC, and full-IMDb generated/interpreted RDC.
- `partition_ablation`: 35 jobs (seven datasets × five strategies), seed 17,
  WA sampling, 8,192 rows/table, K <= 64. These reproduce the Table 4 configurations.
- `tkhist`: seven new author-operator schema-transfer jobs, 200 grid edges,
  top-k 10 and 4,000 dominant keys per published/supplied training path. This is an extension
  beyond the frozen clean paper. The upstream two-path product formula receives the bridge table row count
  instead of its STATS-specific constant (91,976); queries with more than two
  domains or without a unique bridge are unsupported.
- `all`: all three suites. It does **not** include every historical experiment.
- FLAT/SumRDF, later non-STATS/non-IMDb RDC additions, certificate experiments,
  sampling-budget sweeps, new seeds and PRICE pretraining are excluded because
  they are not rows of the specified clean paper.

The manifest contains exact ordered SQL/truth pairs, zero-based WA training and
held-out indices, evaluation indices (all queries), data file SHA-256/size,
upstream commits, per-row configurations, historical provenance, timing fields,
repetitions, timeouts and fresh-run resource limits. The 4-hour preparation and
12-hour job limits are **new operational safeguards**, not historical timings.
BayesCard's supplied planner metadata and PRICE's published checkpoint retain
unavailable pretraining/build cost disclosures; they are not called zero-cost.

## Before renting: prepare and transfer

Run from the repository root:

```sh
python3 full_scale_benchmark/server/runner.py audit
python3 full_scale_benchmark/server/runner.py plan --suite all > server-plan.json
python3 full_scale_benchmark/server/bundle.py --output /tmp/cardest-server.tar.gz
```

Transfer that archive with scp/rsync, extract into a new server directory as an
ordinary user. The input inventory is approximately 3.52 GiB before compression.
Baseline Git repositories are fetched at pinned commits by setup; prepared data,
fixed metadata and PRICE weights are included. Do not copy Mac virtualenvs,
site-packages, build folders or PostgreSQL data directories to Linux.

`freeze.py` is an authoring tool, not part of normal reproduction. Never rerun it
to bypass a checksum failure. `bundle.py --lock-code` likewise creates a new code
inventory and must not be used to hide a changed implementation.

## Install on Ubuntu x86-64

```sh
bash full_scale_benchmark/server/setup_linux.sh
```

The script uses sudo **only for OS packages**. It creates Python 3.9.23 and
3.12.11 environments with uv, installs the preserved package pins, isolates the
FactorJoin pomegranate overlay, builds C++ with the bundled, hash-locked Eigen 3.4.0 headers and runs CTest. It builds
pinned PostgreSQL/PilotScope and patched XDB from exported source in `.server/`.
No estimator algorithm changes are introduced. Installation logs, installed
package lists, database configuration and CMake outputs remain in `.server/`.
Setup also runs a tiny native-driver/transport and pickle-reload parity check
for TKHist, retained under `.server/tkhist-validation/`. This is not a dataset
benchmark and does not start the campaign.

The package locks reproduce legacy dependency versions, not an assertion that a
clean Linux installation has already been tested. Setup is fail-fast: resolve a
failure explicitly rather than silently upgrading packages. See `AUDIT.md`.

## Run and resume

Use tmux if the run should survive an SSH disconnection. The server must remain
running. Do not run other benchmark/build jobs concurrently.

```sh
.server/legacy/bin/python full_scale_benchmark/server/runner.py run \
  --suite main --output server_runs/main
```

Repeat the **same command** to resume. Finished jobs are hash-verified and skipped.
Failed/interrupted jobs are retained and skipped by default. Retry explicitly:

```sh
.server/legacy/bin/python full_scale_benchmark/server/runner.py run \
  --suite main --output server_runs/main --retry-failed
```

Retries use a fresh attempt directory, preserving the previous partial models,
logs and results. Resume is at **job boundaries**, not within partially trained
models or a partly evaluated workload. Existing workers save per-query progress,
but a failed job is restarted in a new attempt to avoid changing timing/cache scope.

A dataset/method subset and the separate ablation suite:

```sh
.server/legacy/bin/python full_scale_benchmark/server/runner.py run \
  --dataset tpch_0.01 --method block --output server_runs/main
.server/legacy/bin/python full_scale_benchmark/server/runner.py run \
  --suite partition_ablation --output server_runs/partitions
.server/legacy/bin/python full_scale_benchmark/server/runner.py run \
  --suite tkhist --output server_runs/tkhist
```

TKHist uses the unmodified author source pinned at `db211d21b252d163cabeb8aea65cb3380969a093`
on branch `JOB-light`. Setup fetches this source and installs KDEpy 1.1.12 and
normflows 1.7.3 (required by upstream imports, although histogram inference does
not use neural density models). The supplied-schema wrapper bypasses the
dataset-specific SQL timestamp parser; it calls the original histogram fitting,
joining, selectivity and dominant-key filtering operators. It retains upstream
`Id`/`id` primary-key recognition and supplies the unique bridge table cardinality to the original two-path product
formula; it does not extend that formula to more domains. Failures remain in per-query records and coverage. Details and the
local seven-dataset comparison are in `full_scale_benchmark/TKHIST.md`.

The new manifest preserves the original 108 jobs and adds seven TKHist jobs;
`manifest.before_tkhist_20261123.json` retains the previous inventory. Existing
run directories belong to their original manifest; use a new output directory
with the extended manifest.

There is a nonblocking machine-wide benchmark lock. Seeds, thread counts,
per-row repetitions/timeouts and build recipes come from the frozen manifest.
Preparation stages build fresh models; old models/results are never used as
fresh measurements. Whole subprocess wall time is retained separately from the
paper's estimator preprocessing metric. Block/WA/CC receive the same mapping
compaction and the compact state is used for inference. Compaction is included
in fresh construction time; the paper applied it after historical measurements.
New server timings therefore form a new cohort, not bit-for-bit time reproduction.

## Persisted outputs

```
server_runs/main/
  manifest.json                 # frozen copy; changed manifests rejected
  environment-*.json            # retained for every invocation
  comparison.json/csv/tex        # regenerated after each job
  REPORT.md
  stats__factorjoin/
    status.json                 # atomic job status + result checksum
    attempt-001/
      configuration.json
      reproduction.json
      stage-00.log, ...
      resources-00.jsonl, ...    # process-tree RSS, system swap deltas, Linux PSI
      training/                 # fresh source export, data transport, model, logs
      evaluation/.../result.json # atomic per-query CE/E2E results
```

For C++ jobs, source fixture, original state, compact state, conditional sidecar
and compaction audit are retained in the evaluation directory. PRICE/XDB jobs
have a separate local database cluster retained in their attempt, and PRICE's
published checkpoint is copied there. Storage files are not deleted on completion.
Reported synopsis size excludes build-only data, as defined per estimator;
physical output-directory size is not the synopsis metric.

Resource samples are diagnostics: process-tree RSS can double-count shared
pages, and system swap counters are system-wide. Unavailable counters are null,
never zero. Inspect resource logs before treating a run as swap-free. Timeouts,
query failures and interrupted jobs remain visible; no result is fabricated.

## Generate tables without rerunning

```sh
.server/legacy/bin/python full_scale_benchmark/server/runner.py report \
  --output server_runs/main
```

JSON contains all five metrics, coverage, q-error mean/geometric mean/p50/p95,
and paired CC E2E speed-ups. CSV/Markdown/LaTeX summarize each dataset. Censored
PRICE lower bounds are stored separately from successful E2E distributions.
No script overwrites the published PDF or mixes missing new results with old ones.
Review generated tables before integrating them into the manuscript layout.

To regenerate the frozen **historical reference** (no experiments):

```sh
python3 full_scale_benchmark/server/report.py --reference --output reference_tables
```

It is explicitly labelled historical. `test_server.py` checks its CE, q-error
and selected preprocessing values against the paper's frozen source selection.
The clean paper retains multiple historical timing cohorts; the new server
campaign uses serial fresh-build jobs. Exact historical latency is not expected.

## Validation

```sh
.server/legacy/bin/python full_scale_benchmark/server/test_server.py
ctest --test-dir .server/build --output-on-failure
```

Before the full campaign, run the small TPC-H subset above, inspect persisted
results/resources, then run representative baseline pilots. This preparation was
validated locally; Linux installation and full baseline execution still require
the actual Linux host. No server experiments have been claimed as completed.

### Additional bounded local checks

See [validation/EXTENDED_CHECKS.md](validation/EXTENDED_CHECKS.md) for the fresh
partial reruns and clean-build checks. To repeat a small subset into a new directory:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/server/validate_local.py \
  --output /tmp/cardest-new-partial-check \
  --python multidataset_study/bc-env/bin/python --build cpp/build-eigen \
  --job tpch_0.01__conditional --job tpch_0.01__factorjoin --limit 3
```

The utility enforces 1–5 evaluated queries per job, fresh output directories and
bounded process runtimes. Its results are validation artifacts, separate from
campaign tables. Full training data are retained so estimates remain comparable.
