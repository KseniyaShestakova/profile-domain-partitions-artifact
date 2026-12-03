# Reproducing the current paper

## Compile the complete paper

All author-supplied sources for the full paper and proof appendix are included in
`docs/latex/`, including `acmart.cls`, `pvldb.sty`,
`ACM-Reference-Format.bst`, `references.bib`, tables and figure PDFs.

Install Tectonic, then run `python3 scripts/build_paper.py --check` to verify local
dependencies and `python3 scripts/build_paper.py --install` to compile and replace
`docs/technical_report.pdf` (the build also retains `.paper-build/main.pdf`).
The compiler automatically runs bibliography and reference passes. Standard TeX
packages and fonts come from the Tectonic bundle; its first run may need network
access. Build artifacts and logs stay in `.paper-build/`. The source ZIP provenance
and two normalized input paths are recorded in `review/paper_source.json`.

## Paper selection

`review/current_paper.json` identifies the PDF rebuilt and checked on 2026-12-03. Our method
is PP in the paper, `conditional` in experiment records, and CC in some historical
filenames. Do not rename raw JSON identifiers: scripts use them as stable keys.
The main figures use WanderJoin **10 ms**, PostgreSQL **19.0**, and exclude
Serial V-optimal as a standalone baseline. Serial V-optimal remains in the
partition-strategy ablation. Original 1/100 ms and PostgreSQL 16.15 results are
supplementary, separate cohorts.

| Paper item | Reproduction source |
|---|---|
| Figure 1: CE latency/accuracy | `full_scale_benchmark/figures/ce_tradeoff/plot.py` |
| Figure 2: E2E heatmap | `full_scale_benchmark/figures/e2e_heatmaps/plot_merged_e2e.py` |
| Figure 3: execution heatmap | `full_scale_benchmark/figures/e2e_heatmaps/plot_merged_execution.py` |
| Figure 4: plan agreement | `full_scale_benchmark/figures/e2e_heatmaps/plot_plan_agreement.py` |
| Figure 5: partition q-errors | `full_scale_benchmark/figures/e2e_heatmaps/plot_partition_qerrors.py` |
| Table 3: preprocessing/state | Main job `metrics`; selected server resource audit, and 10 ms supplement |
| Table 4: conditional counts vs sampling | `server_followup/campaign.py`, frequency stage; summary `table6` |
| Table 5: E2E/execution times | Native/WanderJoin reports; bundled `runtime_comparison_table.tex` |
| Table 6: partition costs/latency | `server_followup/campaign.py`, partitions stage; summary `table4_5` |

Directory prefixes omitted in the table are `full_scale_benchmark/`. Historical
JSON names `table4_5`/`table6` predate the current paper's table numbering.
Do not confuse them with the current Table 4 or 6. The older PDF retained by the
frozen native manifest is provenance, not the current paper's result selection.

## Restore and verify

```bash
python3 scripts/reproduce.py restore
python3 scripts/reproduce.py verify
python3 review/verify_export.py
```

Python 3.9+ is needed for utilities. Restoration uses the standard library and
requires roughly 10 GiB of free space; fresh baseline builds need much more.
Restored inputs are gitignored. The inventory protects every chunk, restored
file, source/configuration and supplied numerical reference. The original
full EC2 archive is not included: it contains large training intermediates.
Compact summaries/plans/timings and the new WanderJoin raw-result archive are
included. Full fresh reruns emit complete per-query measurements.

## Set up Ubuntu x86-64

```bash
python3 scripts/reproduce.py setup
```

This invokes `server_native_duckdb/setup_linux.sh` as a non-root user with sudo.
It installs OS tools, Python 3.9.23 and 3.12.11 environments and package locks,
pinned upstream baselines, PostgreSQL 16.15/19.0, the PRICE PostgreSQL fork,
XDB, Eigen 3.4.0, the C++ estimator and patched DuckDB v1.4.5. See the frozen
native manifest and `server/manifest.json` for commits, source hashes and settings.
Do not upgrade the DuckDB version independently: injection patches are versioned.
Local build receipts record the binary SHA; compiler-dependent binary differences
are allowed only while source/integration contracts remain unchanged.

Before benchmarking, allow at least 40 GiB free after setup, preferably more for
all fresh intermediates. The reference volume was 200 GiB. The original model
training paths and preprocessing timings are retained; query execution is always
one-threaded. Do not overlap installation, model building, or unrelated jobs
with timed measurements. Individual scripts use the same shared flock.

## Run independently or inside tmux

```bash
python3 scripts/reproduce.py smoke
python3 scripts/reproduce.py baselines
python3 scripts/reproduce.py ablations
python3 scripts/reproduce.py truecard
python3 scripts/reproduce.py wanderjoin
```

Alternatively `bash scripts/launch_tmux.sh` executes these five stages in order.
Setup and data restoration are separate prerequisite steps. Smoke trains full
models but times only the first two queries; its output is separate from full
measurements and must never be pooled. All stage commands stop on technical
errors. Inspect `server_runs/pipeline/pipeline.log` and per-job status/logs.
No stage of the public entry point requests automatic machine shutdown.

The original native runner resumes verified completed jobs at job boundaries.
Use its explicit `--retry-failed` option after diagnosing a failure; do not erase
prior attempts. The supplemental WanderJoin runner also requires
`run.sh run --retry-failed --archive` for failed attempts. Ablation workers have
strong historical overwrite checks; use a fresh output location for a repeated
measurement cohort. TrueCard validates completed query files on resume.
Never combine smoke measurements or different timing cohorts silently.

Main baseline results are in `server_runs/full/`; controls in
`server_runs/dataset_end_cc/`; ablations in `server_runs/paper_tables/`;
TrueCard in `server_runs/oracle_cardinalities/`; supplemental WanderJoin in
`server_runs/wanderjoin_budgets/`. The original native roster retains historical
controls (including PostgreSQL 16.15 and Serial V-optimal); the figure selection
excludes them. FactorJoin uses greedy 200-bin construction on STATS, Financial
and SKEW, and `fixed_start_key` on IMDb. Additional STATS 100-bin greedy and
IMDb sampling configurations are separate rows. DeepDB RDC is interpreted;
its historical separate IMDb Python identifier is retained.

## Measurement definitions

- Fresh full-query CE: one untimed warm-up, three timed estimates. Each query
  contributes its median estimate and median latency. Figure 1 plots the
  arithmetic mean latency and geometric-mean q-error over successful queries;
  estimate and truth are floored at one for q-error.
- E2E: fresh cardinalities for all connected subplans, injected into DuckDB's
  native optimizer, then fresh native preparation and execution in DuckDB.
  One untimed warm-up and three timed attempts per query/configuration;
  workload means/medians and speed-ups use per-query median timings.
- Injection checks, loading, index creation and ANALYZE are outside online
  measurement. Execution uses PK+FK ART indexes on real data. SKEW has repeated
  join keys and uses nonunique ART indexes without synthetic PK/FK constraints.
- The timeout protects the native preparation/execution phase for 120 seconds;
  external CE is outside that timer. A timed-out repetition contributes 120 s
  to execution and total E2E before taking the query median. Other failures
  remain explicit; they are not assigned a fabricated runtime or estimate.
- WanderJoin `WITHTIME`/`REPORTINTERVAL` specify 1, 10 or 100 ms. Each candidate
  join order first receives 100 trial walks outside the main sampling timer.
  SQL processing, order selection and transport are charged to measured CE
  latency. These configurations do not imply complete estimation within budget.
- TrueCard reuses matching published counts only after consistency checks on
  the frozen data, computes missing/disagreeing counts, and saves receipts/cache.
  Exact counting is offline and excluded from execution comparisons. No free
  TrueCard E2E estimator time is asserted. Its execution comparisons use its
  fresh paired PP reference, separate from the original baseline PP cohort.
- Physical-plan comparison ignores estimated-cardinality annotations; comparison
  requires valid retained plans. Counts of matching plans and coverage remain
  explicit. A speed-up greater than one favors PP (`baseline / PP`).
- Eleven partition strategies share at most 64 blocks/domain and the same
  storage cap within each dataset. CE uses two warm-ups and seven calls/query;
  preprocessing uses three constructions. Caps are frozen from original PP
  allocations, not fitted using errors on evaluation queries. Actual sizes vary.
- Conditional-count/sampling ablations use ten paired seeds; reported q-error
  quantiles are averages of per-seed quantiles. The storage-matched sample
  allocation targets the PP state's actual serialized size using bytes only.

Fresh result files retain all CE samples, truth identities, injected maps,
verification traces, physical plans, stage timings, preprocessing/state metrics
and query failures. Native `runner.py report`, `server_followup/recompute_tables.py`
and `server_oracle/report.py` document their raw schemas. Supplemental
`server_wanderjoin/run.sh report` regenerates its tables; its supplied CC reference
is explicitly the historical EC2 cohort. When comparing newly measured baseline
and supplement cohorts, use their raw per-query times and identify the cohort.

## Tables from saved server measurements

`python3 scripts/reproduce.py tables` writes Tables 3–6 and an optional
plan-agreement table into `output/paper_tables/`, directly from the selected
server JSON. Units, source cohorts, missing values and timeout treatment are
retained. Include the generated files with `booktabs` and `graphicx` loaded.
The script selects the 10 ms preprocessing and state measurements as well as
the 10 ms CE/E2E measurements. Its inputs keep full numeric precision.

## Figure rendering and evidence

Use `python scripts/reproduce.py figures --font-dir ...` in the plotting venv.
The bundled `server_results.json` files deliberately select the paper's measured
EC2 cohort; rendering does not substitute fresh measurements automatically.
Per-renderer `--data`/`--output` accept alternative compatible summaries, keeping
new measurement cohorts separate. Source result SHA values are retained.

Linux Libertine regular/bold are required. Default fonts do not silently fall
back; PDF fonts are embedded and SVG text remains editable. Layout and numeric
labels follow the current paper; small rendering differences can arise from
Matplotlib/FreeType versions. Full precision is retained in JSON; displayed
rounding does not change aggregation.
