# Reproduce the current write-up

## Preserved-model FactorJoin progressive inference comparison

The November 25 progressive campaign is separate from the selected paper rows.
It preserves all seven historical FactorJoin results and the standalone
PostgreSQL campaign, recording their hashes before and after measurement. It
reloads the same trained FactorJoin models and key-pair views; no training or
binning is repeated. Published result selections and evidence locks are not
updated by this campaign.

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/test_factorjoin_progressive.py
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/run_factorjoin_progressive.py \
  --output full_scale_benchmark/results/factorjoin_progressive_NEW
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_factorjoin_progressive.py \
  --input full_scale_benchmark/results/factorjoin_progressive_NEW
```

The runner acquires the exclusive benchmark-machine lock itself. Each dataset
uses a separate process and one loaded DuckDB database. Independent and
progressive FactorJoin alternate first position across queries/repetitions.
Both receive three standalone CE measurements, three all-connected-subplan
batch measurements, and three shared-optimizer E2E measurements with the existing
60-second execution limit. Full-query standalone inference starts with no
computed subplans; batch latency measures preparation, serialization and
query-scoped reuse together. Those latency scopes must not be interchanged.
Warmups/audits cannot populate a timed planning call's cache.

The pinned upstream `get_cardinality_bound_all()` expects dictionary-valued
1D factors (`table_len`, `na_values`, key-indexed PDFs), while its retained
`get_all_id_conidtional_distribution_bn()` produces array-valued 2D factors.
The new `factorjoin_progressive.py` implements progressive computation reuse
around the working 2D inference path: conditional BN results are keyed by their
complete arguments, and elimination results by their input factors, variables,
key group and active bucket view. Mutable metadata is copied; numerical PDFs
are only read by downstream inference. All caches and temporary instance-method
overrides are discarded on success or failure. Upstream source is unchanged.
This is an adapter for progressive 2D reuse, not a claim of executing the old
incompatible batch function or reproducing the paper's native PostgreSQL E2E.

Every connected subplan is checked against fresh independent inference outside
timing. Saved timed progressive estimates and chosen join orders are checked
again; full-query predictions are compared with the preserved historical
results. `comparison.json`, `comparison.txt`, `per_query_comparison.csv` and
`validation.json` record accuracy, latency scopes, paired planning/E2E ratios,
historical PostgreSQL/FJ gaps, coverage and source-preservation checks. Fresh
paired ratios isolate the reuse change; comparisons with historical PostgreSQL
remain comparisons across timing cohorts. A limited smoke run is not a full
618-query validation.

This is the current runbook for `output/pdf/block_point_estimation.tex`. The older
README sections describe historical experiments; they do not select the current
paper rows. Run every command below from the checkout root. Commands do not send
messages to other chats. Use new output directories for new measurements.

## What is preserved and what a rerun means

`reproduction/reproduction.json` selects the input reports, overrides, PRICE
experiments, output folders, interpreters, PostgreSQL directories and ports.
Paths are relative to the checkout unless explicitly absolute. Pass `--config
my-config.json` to the updated entry points, or set `CARDEST_REPRO_CONFIG`.
`CARDEST_REPO_ROOT` relocates the checkout; tools can also be selected with
`CARDEST_PYTHON`, `CARDEST_STATISTICS_PYTHON`, `CARDEST_PDF_PYTHON`,
`CARDEST_TECTONIC`, and `CARDEST_PDFTOPPM`.

The current selection contains 75 baseline/variant source records over seven
datasets (618 query instances). It includes two explicitly adapted historical
rows and 27 supplied-schema/original-relationship transfers. Transfers retain
upstream algorithms but do not claim to reproduce a published experiment on
each supplied dataset.
FLAT and other unavailable cells have no fabricated rerun recipe.
`reproduction/evidence.lock.json` also locks the native Eigen measurements,
certificate experiments, partition ablation and separate native PRICE evidence.
`reproduce.py snapshot` intentionally creates a **new** inventory; it is not a
repair command for a failed audit. Preserve the old lock before selecting new runs.

Regenerating the report uses saved measurements. Rerunning performs inference
and execution again. Reloading an existing model retains its original build-cost
attribution. Fresh training uses the separate commands below. Exact historical
wall times are not an acceptance criterion: sampling, ANALYZE, floating-point
libraries and scheduling can change results. Source/query/truth hashes, counts,
coverage, state sizes and original-entry-point parity are the acceptance checks.

## Setup

Validated measurements used macOS/Apple Silicon, Python 3.9.6, DuckDB 1.4.5 and
single-thread numerical libraries. The isolated statistics/LpBound environment
uses Python 3.12, pandas 2.2.3, DuckDB 0.10.1 and OR-Tools 9.12.4544. A clean Linux
or Windows reproduction has not been run; do not silently upgrade incompatible
legacy packages to make installation succeed. Keep the compiler/OS versions
with the new run's environment record.

Prerequisites: Git, tar, a C/C++20 compiler, CMake, make, Eigen 3.4.0 (vendored
headers are available), Bison 3.x/Flex for database source builds, Python 3.9 and
3.12, HDF5/PyTables build dependencies, Java/Javac for adapted SumRDF, PostgreSQL
13 tools for PRICE, Tectonic (or an equivalent LaTeX installation), and Poppler's
`pdftoppm`. System-package installation depends on the OS; the doctor command
reports missing tools rather than substituting another engine.
The flock-based orchestration requires Linux/macOS; on Windows use WSL2 rather
than running those wrappers in native Windows Python.

```sh
python3.9 -m venv .repro/legacy
.repro/legacy/bin/python -m pip install -r full_scale_benchmark/reproduction/environment-legacy.freeze.txt
python3.12 -m venv .repro/statistics
.repro/statistics/bin/python -m pip install -r full_scale_benchmark/reproduction/environment-lpbound.freeze.txt
python3.12 -m venv .repro/pdf
.repro/pdf/bin/python -m pip install pypdf fonttools

export CARDEST_PYTHON="$PWD/.repro/legacy/bin/python"
export CARDEST_STATISTICS_PYTHON="$PWD/.repro/statistics/bin/python"
export CARDEST_PDF_PYTHON="$PWD/.repro/pdf/bin/python"
export CARDEST_TECTONIC="$(command -v tectonic)"
export CARDEST_PDFTOPPM="$(command -v pdftoppm)"
export PYTHONHASHSEED=0
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMBA_NUM_THREADS=1

"$CARDEST_PYTHON" full_scale_benchmark/setup.py --fetch --deps --sumrdf-java
"$CARDEST_PYTHON" -m pip install --target full_scale_benchmark/reproduction/deps_factorjoin --no-deps pomegranate==1.1.2 apricot-select==0.6.1
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/build --parallel 4
ctest --test-dir cpp/build --output-on-failure
"$CARDEST_PYTHON" full_scale_benchmark/setup.py --verify
"$CARDEST_PYTHON" full_scale_benchmark/test_contract.py
"$CARDEST_PYTHON" full_scale_benchmark/verify_native_session.py
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py doctor
```

Use the supplied environment directories instead if already installed. Freeze
files specify Python packages; they do not package native libraries or trained
artifacts. The current checkout must include the selected result directories,
their trained models/source exports, PRICE checkpoint and required source data.
An inventory of JSON results alone is insufficient for fresh training.

### Source data and workload identity

| Dataset | Required preserved input / provenance | Queries |
|---|---|---:|
| STATS-CEB | `real_ce_benchmark/data/{stats.sql,*.csv}`, `real_ce_benchmark/results.json`, `real_ce_benchmark/archived/stats_CEB_sub_queries.sql`; `full_scale_benchmark/stats_ceb_verification.json` | 146 |
| IMDb 1% | `multidataset_study/baseline_data/imdb_1pct/{manifest.json,*.csv}`, `imdb_1pct_results.json`, original JOB-light SQL; preserve `multidataset_study/imdb/` too | 70 |
| IMDb full | `imdb_full_study/data/imdb_full.duckdb`, `queries.json`, `source_manifest.json`; six raw CSVs under `reproduction/data/imdb` for original baseline training | 70 |
| Financial | `financial_study/data/`, `queries.json`, `data_manifest.json` | 106 |
| TPC-H .01/.1 | `multidataset_study/baseline_data/tpch_0.01/` and `tpch_0.1/` CSVs/manifests plus their `multidataset_study/*_results.json` workload records | 53 each |
| TPC-DS 1 | `tpcds_study/data/`, `queries.json`, `data_manifest.json` | 120 |

The authoritative loader is `sampling_study/run.py:load`, called through
`cpp/tools/benchmark_full_preprocessing.py`. Preserve the fitted maps under
`partition_search/spectral_adjustments`, `imdb_full_study`, `financial_study`,
and `tpcds_study` for the certificate/historical parity checks. Do not regenerate
queries, remap categorical codes, replace NULLs, or import another snapshot.

If full IMDb is missing, acquire the CWI archive from the URL recorded in
`imdb_full_study/source_manifest.json`, place it at `imdb_full_study/data/imdb.tgz`,
then run `"$CARDEST_PYTHON" imdb_full_study/prepare.py` in a fresh data directory.
The script checks SHA-256
`25f9d893c54f903366e0c263f88db0d429dbc2b159d4987ebc1e203242a7e988`.
It refuses to overwrite a database. This preserves the canonical title NULL
responsible for the six historical native-PG count differences. Other data
acquisition/projection commands are in the respective dataset READMEs; prepared
snapshot preservation is required for the exact currently selected workload.

## Audit and regenerate the current report

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py audit
python3 full_scale_benchmark/reproduction/test_reproduction.py
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py plan \
  --output full_scale_benchmark/results/fresh_online --save rerun-plan.json
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py tables
"$CARDEST_TECTONIC" --keep-logs -o output/pdf output/pdf/block_point_estimation.tex
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py validate
```

The audit checks source SHA-256 values, every selected SQL/truth pair, all locked evidence files, and the PDF hash against its validation record. A failed
hash check is an error to investigate, not permission to regenerate a lock.
`plan` exports argv arrays, shell commands, configurations, source hashes, tracks
and five-metric values for **every selected row**, using its original number of
repetitions and timeout. It runs no experiment. `tables` verifies sources and
regenerates metric/CC speed-up tables; `validate` checks their numerical agreement,
censoring and source preservation and renders affected pages. Inspect those PNGs
for clipping/overlap before publishing; automatic validation leaves visual QA pending.

All measurement, model preparation, compilation and PDF/rendering jobs should
hold `results/benchmark_machine.lock`. Wrap standalone heavy commands as follows;
do not nest two lock wrappers around the same job:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py COMMAND ARGUMENTS
```

The `rerun`, `tables` and `validate` entry points already acquire the lock. For a
standalone online rerun of the selected sources (existing original trained models
are reloaded), choose new output directories:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py rerun \
  --dataset stats --method factorjoin --output full_scale_benchmark/results/fresh_factorjoin_online
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py rerun \
  --output full_scale_benchmark/results/fresh_all_online
```

These commands measure new online estimates/executions; they do not reproduce
the original interleaved scheduling. Original cohort commands follow below.
Do not replace unavailable methods with a different adapter or combine a model's
accuracy with another implementation's latency.

### Full isolated report-regeneration check

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py check-report \
  --output full_scale_benchmark/results/my_report_check
```

This command holds the shared lock for the entire check. It snapshots protected
published inputs, creates an isolated report/config, verifies all selected rerun
commands and recorded binning/type/metadata choices, reruns the PRICE parity
and source audits, regenerates baseline/CC/PRICE, partition and certificate
reports, checks the independent certificate verifier and the native Eigen
summary, then compiles the full PDF. It compares every reported metric,
all variant speed-up summaries, LaTeX table rows and the complete extracted PDF
text against the current publication. All pages are rendered for visual QA.
The original results, published LaTeX and PDF are hash-checked again at exit.
No benchmarks, training or PostgreSQL server are started.

If a script fails, logs and a failed validation JSON remain in that workspace;
fix the cause, then repeat with `--resume`. Do not reuse it for a different
published selection. Inspect the rendered pages before marking visual QA passed.
The checked run on November 13, 2026 preserved all 75 selected records, 225
speed-up summaries and 516 LaTeX table rows. Its 64-page PDF had identical
extracted text, and all 192 protected input files were unchanged. See
`results/report_regeneration_20261113/regeneration_validation.json`.
After the FactorJoin adapter correction, the complete check was repeated in
`results/factorjoin_report_regeneration_20261113/`: all 75 sources, 225 speed-up
summaries and 516 table rows reproduced the updated 64-page report. Extracted
PDF text was identical and all 170 protected inputs were unchanged during that
check. All pages and the changed protocol, Financial, TPC-H and discussion pages
were visually inspected. The former check remains historical evidence.
The subsequent PRICE metadata correction passed the same full check in
`results/price_report_regeneration_20261113/`: 75 sources, 225 speed-up summaries,
516 table rows and identical extracted text for all 64 pages. All 189 protected
inputs remained unchanged during regeneration. Full-report overview and updated
protocol, metrics, CC tables and discussion pages passed visual review.
The LpBound numeric-encoding update was validated in
`results/lpbound_report_regeneration_20261113_published/`: all 75 sources,
225 speed-up summaries and 516 table rows reproduce the final 64-page report,
with identical extracted PDF text and all 228 protected inputs unchanged during
regeneration. Final pages passed visual review. Earlier layout-check workspaces
are intermediate checks rather than the current published validation.
The TPC-DS adapter reuse passed the complete check in
`results/tpcds_report_regeneration_20261113/`: all 75 sources, 225 speed-up
summaries and 516 table rows reproduce the updated 64-page report. Extracted PDF
text matches, and all 257 protected inputs remained unchanged during regeneration.
The five changed rendered pages passed visual review; the other 59 pages are
pixel-identical to the previously reviewed report.

A previous evidence inventory may correctly reject a deliberately updated paper
selection. Run this full comparison first; archive the old inventory and create
a new `snapshot` only after numeric, source-preservation and visual checks pass.
A snapshot alone is not validation.

### Select new measurements without overwriting the old paper

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py new-config \
  --output full_scale_benchmark/results/new_report --save new-report.json
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py --config new-report.json promote \
  --dataset stats --method factorjoin --result PATH_TO_NEW_RESULT_JSON
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py --config new-report.json tables
```

`promote` verifies SQL/truth identity and computes all measured metrics from that
result. It preserves other overrides. Do this for each intended replacement;
inspect CE/E2E coverage and errors first. For new PRICE measurements, set
`paths.shared_price` to the fresh two-dataset PRICE run, run its parity audit and
report scripts with that config, then regenerate tables. For new native PRICE
set `paths.native_price` and turn off only
`validation.require_historical_native_indices`; retain 300-second censoring.
For fresh whole C++ cohorts, update `paths.other_comparison` and
`paths.imdb_comparison` to their new comparison JSON files. The chosen paths are
explicit configuration data, not hidden date-based source discovery.
When publishing a genuinely new native PG cohort, review its static audit and
timing-anomaly narrative as well as the generated numbers; the current prose
describes the preserved historical import and query-59 audit.

## Fresh preprocessing/training and original cohorts

Below `RUN=full_scale_benchmark/results/my_reproduction` is a new user-chosen
directory. Apply the lock wrapper to each heavy command. Commands with `--artifact`
use the newly trained artifact, not a historical filename. The generated rerun
plan records the currently selected artifacts for inference-only reproduction,
including earlier one-repetition cohorts. The fresh original-pipeline examples
below normally use three online repetitions; use the exported row commands to
preserve each historical row's exact repetition count.

### C++ Block, WA and CC

```sh
RUN=full_scale_benchmark/results/my_reproduction
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_conditional_counts.py --output "$RUN/imdb_cc"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/interleave_conditional_counts.py --input "$RUN/imdb_cc"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_conditional_counts.py \
  --run "$RUN/imdb_cc/conditional/imdb_full/ours" --reference "$RUN/imdb_cc/block/imdb_full/ours"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/report_conditional_counts.py --input "$RUN/imdb_cc"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_conditional_datasets.py --output "$RUN/other_cc/evaluation"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_conditional_datasets.py \
  --output "$RUN/other_cc/uncapped_evaluation" --uncapped --reference "$RUN/other_cc/evaluation"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/report_conditional_datasets.py --input "$RUN/other_cc"
```

The full IMDb interleaver loads all three built states. The six-dataset capped
runner interleaves Block/CC, verifies independent SQL aggregates and connected
subplans, and preserves the previous Block byte caps from `paths.block_reference`.
Historical WA sources remain explicit in `paths.legacy_sources` and
`paths.imdb_workload_sources`. The current STATS online cohort reloads all three
C++ states together with DeepDB, via `interleave_deepdb_stats.py` below. Set the
selected-sources config to the intended C++ build cohort before that stage.

### Original FactorJoin, BayesCard and DeepDB on full IMDb / STATS

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_original.py factorjoin \
  --dependency-path full_scale_benchmark/reproduction/deps_factorjoin --output "$RUN/fj_stats"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/factorjoin_stats.py --artifact "$RUN/fj_stats" --output "$RUN/fj_stats_online"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/prepare_factorjoin_imdb.py --output "$RUN/fj_imdb"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/factorjoin_imdb.py --artifact "$RUN/fj_imdb" --output "$RUN/fj_imdb_online"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_original.py bayescard \
  --data full_scale_benchmark/reproduction/data/imdb --output "$RUN/bc_imdb"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/bayescard_imdb.py --artifact "$RUN/bc_imdb" --output "$RUN/bc_imdb_online"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_original.py deepdb \
  --data full_scale_benchmark/reproduction/data/imdb \
  --deepdb-count-database imdb_full_study/data/imdb_full.duckdb --output "$RUN/dd_imdb"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_codegen.py "$RUN/dd_imdb"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_imdb.py --artifact "$RUN/dd_imdb" --output "$RUN/dd_imdb_generated"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_imdb.py --artifact "$RUN/dd_imdb" --interpreted --output "$RUN/dd_imdb_python"

"$CARDEST_PYTHON" full_scale_benchmark/reproduction/export_source.py bayescard_stats --artifact "$RUN/bc_stats"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/bayescard_stats_build.py --artifact "$RUN/bc_stats" --stage prepare
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/bayescard_stats_build.py --artifact "$RUN/bc_stats" --stage train --isolated-table-sets
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/bayescard_stats.py --artifact "$RUN/bc_stats" --output "$RUN/bc_stats/final" --isolated-table-sets
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_bayescard_stats.py --artifact "$RUN/bc_stats" --result "$RUN/bc_stats/final/stats/bayescard/result.json"

"$CARDEST_PYTHON" full_scale_benchmark/reproduction/export_source.py deepdb_stats --artifact "$RUN/dd_stats"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_stats_compat.py "$RUN/dd_stats"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_stats_build.py --artifact "$RUN/dd_stats" --stage prepare
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_stats_build.py --artifact "$RUN/dd_stats" --stage rdc_samples
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/deepdb_stats_build.py --artifact "$RUN/dd_stats" --stage train
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/interleave_deepdb_stats.py --artifact "$RUN/dd_stats"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_deepdb_stats.py --artifact "$RUN/dd_stats" --result "$RUN/dd_stats/final/stats/deepdb/result.json"
```

Source commits are checked/exported by the scripts. Preserve BayesCard's fresh-set
constructor workaround, original planner metadata, DeepDB's cleared cross-query
expectation-cache policy and disclosed inner/full-outer normalization mismatch.
Generated and interpreted DeepDB keep separate predictions/timings. Their CLI
parity and count validators are part of the evidence, not optional tuning.
The original-artifact runner records each command and supports `--plan-only`,
`--resume`, and `--stop-after`; resume only unchanged sources/data.

### Currently selected supplied-schema transfers

The November 12 paper update replaced most earlier adapted rows. The exported
plan now routes `original_schema_transfer` and `original_relationship_transfer`
records to their actual original-source workers, rather than `run_one.py`'s
older adapters. It preserves FactorJoin's recorded greedy/naive/fixed-start-key bin
configuration, BayesCard's explicit TPC-H type dictionary, original DeepDB's
relationship strategy, the isolated LpBound frontend and PRICE column metadata.
For example (under the lock, each with a fresh output directory):

```sh
env ORIGINAL_FACTORJOIN_BUCKET=fixed_start_key ORIGINAL_FACTORJOIN_BINS=200 \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/original_transfer.py tpch_0.01 factorjoin --output "$RUN/fj_transfer"
env ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES=1 \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/original_transfer.py tpch_0.01 bayescard --output "$RUN/bc_transfer"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/original_transfer.py stats deepdb --output "$RUN/dd_relationship"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/lpbound_transfer.py financial --output "$RUN/lp_transfer"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_original_transfer.py PATH_TO_RESULT_JSON
```

The `deepdb_relationship` paper label maps to the original `deepdb` transfer
worker; it remains separate from the retained RDC and generated/interpreted
IMDb configurations. A partial result and its nonzero process exit are retained,
not replaced by adapted predictions. The selected PRICE TPC-DS row supplies
`abbrev_col_type.pkl` metadata to the original generators. `plan` emits
`--column-metadata` using the frozen metadata in that selected record, as well
as `--query-timeout 300`; it does not silently infer another type policy.
The earlier raw matrix driver has dated historical inputs and should not be used
as the current selection driver. Prefer the exported per-row commands or `rerun`.

#### FactorJoin adapter correction: Financial and both TPC-H scales

The selected November 13 reruns are under
`results/factorjoin_adapter_fixed_20261113/{financial,tpch_0.01,tpch_0.1}/factorjoin/`.
CE and E2E coverage is 106/106, 53/53 and 53/53, respectively. The previous
measurement files remain unchanged under `results/original_matrix_20261112/`.
Only our `reproduction/original_transfer.py` adapter and its
`reproduction/factorjoin_bridge.py` helper change the integration; every exported
FactorJoin file is byte-identical to commit
`b1ba71475c5e505dc2ca80681a529a539f2eda9f`.

The adapter checks parser/decoder rejection sentinels and returns **1**, retaining
the original bound API's rejection policy; it never replaces them with oracle
zeros. This also guards singleton subplans. Financial's `disp` schema has three
join keys, whereas the original statistics generator creates two-dimensional
statistics only for two-key tables. We prepare all three pair views through that
unchanged API using the original prepared bin IDs. A repeated original preparation
must reproduce byte-identical saved buckets and identical one-dimensional modes.
Inference temporarily selects the matching metadata view; no FactorJoin function
is patched or replaced. Queries with more than two active keys on a table remain
unsupported. The extra preparation is timed and all three serialized pair views
are included in inference state; raw/prepared audit frames and bin-building files
are build-only. All 70 previously successful Financial estimates and all 53
estimates at each TPC-H scale are exactly preserved.

Use a fresh `$RUN` and the setup environment above. These commands each acquire
the benchmark lock and retain the original three CE/E2E repetitions and 60-second
FactorJoin execution limit. PRICE still uses its separate 300-second limit,
no retry after censoring, 300 in aggregates and `> 5min` for censored quantiles.

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/test_factorjoin_bridge.py
for ds in tpch_0.01 tpch_0.1 financial; do
  bucket=fixed_start_key
  if [ "$ds" = financial ]; then bucket=naive; fi
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
    env ORIGINAL_FACTORJOIN_BUCKET="$bucket" ORIGINAL_FACTORJOIN_BINS=200 \
    "$CARDEST_PYTHON" full_scale_benchmark/reproduction/original_transfer.py \
    "$ds" factorjoin --output "$RUN/fj_transfer"
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
    "$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_original_transfer.py \
    "$RUN/fj_transfer/$ds/factorjoin/result.json" \
    --previous "full_scale_benchmark/results/original_matrix_20261112/factorjoin_$bucket/$ds/factorjoin/result.json"
done
```

The validator checks every exported upstream file against Git, independently
recomputes pair modes by grouped counts from the saved raw/bin-assignment audit,
and compares all previously successful predictions, SQL and truth. Per-run
`original_validation.json` records these checks; `coverage_validation.json`
records all 212 queries and three successful execution repetitions each.
Use `promote` for each validated new row, regenerate tables/PDF, run `validate`
and the complete `check-report` command above, and inspect rendered pages before
refreshing the evidence inventory. The prior selection, evidence lock and PDF
are archived under the selected rerun directory's `previous_report/`.

#### LpBound exact numeric transport: Financial and both TPC-H scales

The selected reruns are under
`results/lpbound_encoded_20261113/{financial,tpch_0.01,tpch_0.1}/lpbound/`.
Financial now completes 106/106 CE/E2E (previously 54/106), and each TPC-H
scale completes 53/53 (previously 17/53). All queries complete three CE and
three E2E repetitions, with no timeout or unsupported optimizer subplan.

The adapter's optional `--numeric-encoding rank` supplies the original integer
frontend with an exact ordered-domain representation of the canonical numeric
values. It replaces the unsupported float schema declarations without changing
any upstream source, statistics generator, histogram algorithm, or OR-Tools LP.
For sorted distinct values `x[0] < ... < x[m-1]`, data value `x[i]` maps to
`2*(i+1)`. A query literal equal to an observed value gets that code; otherwise
its insertion position `i` maps to `2*i+1`. Thus every comparison, including
strict inequalities, equality to unseen literals and out-of-domain thresholds,
selects exactly the same rows. NULL stays NULL. Join-role components share a
dictionary, preserving cross-table equality and duplicate multiplicity.
Construction uses only table values and schema roles; no query errors or labels
are inputs. No rounded decimal scale, clamping, or replacement empty-support
estimate is used. Singleton subplans retain the existing unfiltered count bound.

Dictionary construction and encoded-table preparation are charged to build time.
The required online `numeric_encoding.pkl` is included in serialized state,
alongside the statistics-only database, schema, identifier map and base counts.
`build_only.duckdb` and `worker_input.pkl` are audit/build inputs and are excluded
from inference state. The dictionary can be large (especially Financial); it
must not be omitted from memory comparisons. The pinned LpBound worker continues
to use DuckDB 0.10.1, while the shared optimizer executes canonical, unencoded
queries with DuckDB 1.4.5. Predicate encoding and IPC are timed.

From the setup environment above, use a fresh `$RUN`:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/test_lpbound_numeric_encoding.py
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/test_reproduction.py
for ds in financial tpch_0.01 tpch_0.1; do
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
    "$CARDEST_PYTHON" full_scale_benchmark/reproduction/lpbound_transfer.py \
    "$ds" --numeric-encoding rank --output "$RUN/lpbound_encoded"
done
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_lpbound_encoding.py \
  --run "$RUN/lpbound_encoded"
for ds in financial tpch_0.01 tpch_0.1; do
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py promote \
    --dataset "$ds" --method lpbound \
    --result "$RUN/lpbound_encoded/$ds/lpbound/result.json"
done
```

The semantic validator independently checks all transported cells/NULLs, shared
join dictionaries, predicate masks, SQL/truth identity, and 524 distinct connected
subquery counts (254 Financial and 135 at each TPC-H scale), including singletons
and full queries. It also checks the pinned upstream source, all repetitions,
coverage and exact serialized-state accounting. Unit tests cover negative values,
strict/non-strict bounds, absent literals, adjacent float64 values, NULLs and join
duplicates. `encoding_validation.json` records audit counts and state hashes.
`plan`/`rerun` retain `--numeric-encoding rank` for these selected rows and leave
other LpBound configurations unchanged.

Keep the existing **60-second LpBound execution limit** and three repetitions;
PRICE's separate **300-second, no-retry censoring rules** remain unchanged.
After validation, regenerate tables and PDF, run `validate` and the full
`check-report`, inspect rendered pages, and only then refresh the evidence
inventory. The previous selection, raw results and publication remain preserved;
the selected run archives its predecessor under `previous_report/`.

#### Reusing the same adapters on TPC-DS SF 1

The selected results under `results/tpcds_adapters_fixed_20261113/tpcds/`
complete **120/120 CE and E2E queries for both baselines**, up from FactorJoin's
80/120 and LpBound's 64/120. Every query completes three CE/E2E repetitions,
without a timeout or unsupported optimizer subplan. FactorJoin's prior 80
successful estimates are exactly unchanged; its 18 pair views independently
match grouped counts. LpBound's audit checks all 41,422,240 transported cells,
1,022,802 NULL cells, 280 predicate masks and 297 distinct connected-subquery
counts. Pinned upstream source checks pass for both estimators.

TPC-DS uses the same FactorJoin pair-view/return-one adapter and the same optional
LpBound ordered-domain integer encoding. No new estimator logic or upstream
source edits are required. Preserve FactorJoin's fixed-start-key/200-bin setting
and LpBound's 5,000 MCVs, 128 buckets and p-max=10. Retain three CE/E2E repetitions
and each baseline's existing 60-second execution limit; PRICE's 300-second
censoring/no-retry policy is unchanged.
`adapter_reuse_provenance.json` verifies that both estimator adapters and their
helpers are byte-identical to the selected Financial runs. Old measurements and
the preceding write-up remain archived; `previous_report/` and the validation
JSON files in the selected run preserve the transition.

With a fresh `$RUN`, run each measurement and semantic audit under the lock:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  env PYTHONHASHSEED=0 ORIGINAL_FACTORJOIN_BUCKET=fixed_start_key ORIGINAL_FACTORJOIN_BINS=200 \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/original_transfer.py \
  tpcds factorjoin --output "$RUN/tpcds_adapters"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/lpbound_transfer.py \
  tpcds --numeric-encoding rank --output "$RUN/tpcds_adapters"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_original_transfer.py \
  "$RUN/tpcds_adapters/tpcds/factorjoin/result.json" \
  --previous full_scale_benchmark/results/original_matrix_20261112/factorjoin_fixed_start_key/tpcds/factorjoin/result.json
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_lpbound_encoded_workloads.py \
  --run "$RUN/tpcds_adapters" --datasets tpcds
for method in factorjoin lpbound; do
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py promote \
    --dataset tpcds --method "$method" \
    --result "$RUN/tpcds_adapters/tpcds/$method/result.json"
done
```

The FactorJoin audit independently checks pair modes, unchanged pinned source,
and parity of previously successful full-query estimates. The LpBound audit
checks every encoded cell/NULL, shared join dictionaries, predicate masks,
canonical full-query and connected-subquery counts, source and state hashes.
`validate_lpbound_encoded_workloads.py` generalizes the same checks to requested
datasets; the earlier three-workload validator remains frozen with its evidence.
Charge all additional original pair-statistics construction, pair views, integer
encoding and required dictionaries to preprocessing and online state. Build-only
frames/databases are retained for audits and excluded from inference state.
Regenerate tables/PDF, run `validate` and `check-report`, inspect rendered pages,
and archive the previous inventory before selecting a new evidence snapshot.

### LpBound, XDB and historical adapted rows

```sh
"$CARDEST_STATISTICS_PYTHON" full_scale_benchmark/reproduction/lpbound_stats.py --output "$RUN/lp_stats"
"$CARDEST_STATISTICS_PYTHON" full_scale_benchmark/reproduction/prepare_lpbound_imdb.py --output "$RUN/lp_imdb"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/lpbound_common.py --artifact "$RUN/lp_stats" --dataset stats --output "$RUN/lp_stats_online"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/lpbound_common.py --artifact "$RUN/lp_imdb" --dataset imdb_full --output "$RUN/lp_imdb_online"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_xdb_matrix.py \
  --datasets stats imdb_full imdb_1pct financial tpch_0.01 tpch_0.1 tpcds \
  --budget-ms 100 --execution-repeats 3 --output "$RUN/xdb"
```

LpBound keeps the original 5,000-MCV/128-bucket/p-max=10 settings and integer
threshold normalization. Its statistics-only full-IMDb deployment is validated
by its preparation script. Native LP-only checks are separate; they do not
replace frontend-inclusive latency. XDB needs its pinned fork built first:
apply `reproduction/patches/xdb_null_join_key.patch` to a clean exported XDB
source; configure with `--without-readline --without-zlib` and an absolute prefix,
then `make -j4`, `make install`, and `initdb -D PATH_TO_NEW_XDB_CLUSTER`.
On macOS the recorded CFLAGS are
`-O2 -Wno-error=implicit-int -Wno-error=implicit-function-declaration`.
Set `tools.xdb_bin` and `paths.xdb_data`; the runner manages server lifetime.
The original README's XDB section records the Bison/NULL-walk compatibility details.

For a new XDB build (Bison 3.x must be first on PATH):

```sh
CARDEST_XDB_SOURCE="$PWD/.repro/xdb-source"
CARDEST_XDB_PREFIX="$PWD/.repro/xdb-install"
mkdir -p "$CARDEST_XDB_SOURCE"
git -C full_scale_benchmark/vendor/XDB archive 8e9dc8c35b0792c01fe477232a0837a9eb70d32c | tar -xf - -C "$CARDEST_XDB_SOURCE"
patch -d "$CARDEST_XDB_SOURCE" -p1 < full_scale_benchmark/reproduction/patches/xdb_null_join_key.patch
(
  cd "$CARDEST_XDB_SOURCE"
  CFLAGS='-O2 -Wno-error=implicit-int -Wno-error=implicit-function-declaration' \
    ./configure --prefix="$CARDEST_XDB_PREFIX" --without-readline --without-zlib
  touch src/backend/parser/gram.y
  make -j4
  make install
)
"$CARDEST_XDB_PREFIX/bin/initdb" -D "$RUN/xdb_cluster" -A trust
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py --config new-report.json configure \
  --set "tools.xdb_bin=$CARDEST_XDB_PREFIX/bin" --set "paths.xdb_data=$RUN/xdb_cluster"
export CARDEST_REPRO_CONFIG="$PWD/new-report.json"
```

Use a new empty source directory so a patch is not applied twice. Run this setup
before the XDB matrix above. The environment variable lets older orchestrators
inherit the selected config without needing a new CLI flag.

For all remaining adapted FactorJoin/BayesCard/DeepDB/SumRDF/PRICE/LpBound rows
and native DuckDB rows, `plan` emits exact `run_one.py` flags from the selected
record. Use `rerun --dataset NAME --method NAME --output NEW_ROOT` to execute
them. Keep their adapted labels and method-specific coverage. The XDB RNG is not
controlled by the common seed; repeated predictions need not be identical.

## Original PRICE with the shared optimizer and DuckDB

### Financial and TPC-H metadata correction

The selected November 13 PRICE reruns are under
`results/price_adapter_fixed_20261113/{financial,tpch_0.01,tpch_0.1}/price/`.
All 212 queries were attempted. Financial completes 106/106 CE/E2E (previously
16/106); both TPC-H scales complete 50/53 (previously 22/53). The remaining
zero-based indices 24, 48 and 52 fail original feature assertions at each scale:
zero histogram selectivity, or normalized bounds outside the accepted range.
They are CE failures, excluded from successful-pair aggregates, with no
replacement estimate. These runs have no timeouts or unsupported optimizer
subplans on the supported queries. The original PRICE source is unchanged.

`price_transfer_metadata.py` declares a histogram for every canonical numeric
column and retains published discrete-summary/PK declarations where columns
exist. It uses the schema and numeric types, without query-error tuning. The
original generators support overlapping continuous/discrete lists. This fixes
missing Financial date/a11/birth_number and TPC-H order-date/discount histograms;
it does not modify original feature assertions. The same TPC-H metadata is used
at both scales. The metadata pickle is included in measured inference state;
all original statistics construction, PostgreSQL loading/ANALYZE, and model loading
remain in preprocessing. Published pretraining is excluded, not zero.

After the setup above, use a fresh `$RUN` and a stopped isolated PostgreSQL
cluster selected in your config (see initialization commands below):

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/test_reproduction.py
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/price_transfer_metadata.py \
  --dataset financial --output "$RUN/metadata/financial"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/price_transfer_metadata.py \
  --dataset tpch_0.01 --output "$RUN/metadata/tpch"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_price_shared_duckdb.py \
  --datasets financial --column-metadata "$RUN/metadata/financial/abbrev_col_type.pkl" \
  --output "$RUN/price_transfers" --query-timeout 300
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_price_shared_duckdb.py \
  --datasets tpch_0.01 tpch_0.1 --column-metadata "$RUN/metadata/tpch/abbrev_col_type.pkl" \
  --output "$RUN/price_transfers" --query-timeout 300
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/validate_price_transfers.py \
  --run "$RUN/price_transfers"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/audit_price_shared_parity.py \
  --run "$RUN/price_transfers" --datasets financial tpch_0.01 tpch_0.1
for ds in financial tpch_0.01 tpch_0.1; do
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py promote \
    --dataset "$ds" --method price --result "$RUN/price_transfers/$ds/price/result.json"
done
```

The runners acquire no lock themselves, so retain the wrappers above. They
require OS permission for PostgreSQL shared memory. A partially covered PRICE
record uses status `partial_failures`; `promote` accepts it while preserving
coverage and raw tracebacks. Never replace it with a fabricated complete result.
`plan`/`rerun` pass each selected run's frozen `--column-metadata` pickle and
`--query-timeout 300`. Validation checks unchanged pinned upstream Python,
metadata/histogram coverage, all state hashes, canonical SQL/truth pairs,
repetitions, remaining failures, and timeout aggregation. The parity audit checks
the online adapter against original batched inference on fixed PostgreSQL inputs.
It writes separate audit evidence and never supplies inputs to measured runs.

Retain three CE/E2E repetitions, stop after the first timeout, never retry it,
and use **300 seconds** for that query in means, medians, quantiles and paired
ratios. A latency quantile selecting a censored query displays **`> 5min`**.
Feature failures are not censored timings. Regenerate with `tables`, compile the
PDF, run `validate` and the full `check-report`, inspect rendered pages, then
archive/refresh the evidence inventory. The selected rerun directory retains the
preceding publication under `previous_report/`, source configuration under
`measured_config.json`, and validation/parity evidence.

### STATS and full IMDb

This is the main PRICE row on STATS and full IMDb. The original pretrained
checkpoint, published column types, four unchanged original statistics
generators, SQL features, padding and neural model are retained. Fresh canonical
data/statistics are used. PostgreSQL supplies an **online EXPLAIN estimate**;
that call is timed. Singleton estimates are PG estimates, never oracle counts.
The shared optimizer selects a plan, and DuckDB 1.4.5 executes and checks it.

Set `tools.pg_bin` to a PostgreSQL 13 installation's bin directory. With that
installation's `pg_config` on PATH, these commands configure and initialize the
isolated cluster without changing the historical one:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py --config new-report.json configure \
  --set "tools.pg_bin=$(pg_config --bindir)" --set "paths.pg_data=$RUN/price_pg" \
  --set "paths.shared_price=$RUN/price"
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/reproduce.py --config new-report.json init-price-pg
```

The runner starts/stops this cluster and refuses a live cluster. The existing
PilotScope PostgreSQL 13.1 installation can also be used. The shared experiment
does not require cardinality injection or `pg_hint_plan`.

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/run_price_shared_duckdb.py \
  --config new-report.json --datasets stats imdb_full --output "$RUN/price" --query-timeout 300
```

Then audit and publish that run to the isolated report workspace:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/finish_price_shared_duckdb.py --config new-report.json
```

The finalizer checks original batched/online inference parity, original-source
and metadata identity, full canonical SQL/truth coverage, state-file hashes,
all five metrics, paired CC ratios, source preservation and PDF layout. It uses
the configured tools, not a developer's cache directories. Original checkpoint
pretraining and PG server/database-container startup are excluded; exported PG
statistics do not isolate PG runtime/catalog overhead. Base data are excluded
from synopsis bytes. These boundaries remain explicit in the write-up.

**Timeout/censoring contract (unchanged):** execution limit 300 seconds. Stop
repetitions after the first timeout; do not retry it. Substitute exactly 300
seconds in query/workload means, medians, quantiles and paired ratios. Use
empirical nearest-rank latency quantiles; if the selected query is censored,
display `> 5min`, including at P50/P95. Capped aggregates are lower bounds.
`price_policy.py` is shared by reporting and validation. Other historical
baselines retain their recorded 30/60-second protocols; do not relabel those.

### Historical native PRICE / PostgreSQL supplement

This remains a separate experiment: offline neural predictions, exact singleton
counts and PG executor-only timing. It is not the shared-DuckDB PRICE row.
Historical indices 57, 119 and 121 are censored; 112 completed. Do not retry those
saved native timeouts. Continue a stopped saved run with:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/reproduction/price_e2e_original.py \
  --output PATH_TO_SAVED_NATIVE_RUN --resume --continue-from-checkpoint --timeout 300
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/report_price_e2e.py PATH_TO_SAVED_NATIVE_RUN
```

For a fresh native reproduction, use a separate new cluster/output and the same
runner without the resume flags. The following source-build commands reproduce
the saved PG 13.1 fork and compatibility patch; execute the build in an exclusive
machine window. They require new clone/install directories:

```sh
CARDEST_PG_SOURCE="$PWD/.repro/pilot-pg-source"
CARDEST_PG_PREFIX="$PWD/.repro/pilot-pg-install"
git clone https://github.com/alibaba/pilotscope.git "$CARDEST_PG_SOURCE"
git -C "$CARDEST_PG_SOURCE" checkout --detach 3f119f5cf76f1121a434d658a87633c1b9eacc06
git -C "$CARDEST_PG_SOURCE" apply "$PWD/full_scale_benchmark/reproduction/patches/pilotscope_postgresql_macos.patch"
(
  cd "$CARDEST_PG_SOURCE"
  ./configure --prefix="$CARDEST_PG_PREFIX" --without-readline --without-zlib
  make -j4
  make install
  tar -xf plugins/REL13_1_3_9.tar.gz -C plugins
)
python3 - "$CARDEST_PG_SOURCE/plugins/pg_hint_plan-REL13_1_3_9/Makefile" <<'PY'
from pathlib import Path
import sys
if sys.platform == 'darwin':
    p=Path(sys.argv[1]); p.write_text(p.read_text().replace('-Wl,--build-id',''))
PY
make -C "$CARDEST_PG_SOURCE/plugins/pg_hint_plan-REL13_1_3_9" PG_CONFIG="$CARDEST_PG_PREFIX/bin/pg_config"
make -C "$CARDEST_PG_SOURCE/plugins/pg_hint_plan-REL13_1_3_9" PG_CONFIG="$CARDEST_PG_PREFIX/bin/pg_config" install
make -C "$CARDEST_PG_SOURCE/contrib/pg_buffercache" PG_CONFIG="$CARDEST_PG_PREFIX/bin/pg_config"
make -C "$CARDEST_PG_SOURCE/contrib/pg_buffercache" PG_CONFIG="$CARDEST_PG_PREFIX/bin/pg_config" install
"$CARDEST_PYTHON" -m pip install --target full_scale_benchmark/reproduction/deps_pilot \
  -r full_scale_benchmark/reproduction/environment-pilot.freeze.txt
```

PilotScope Python source belongs at `full_scale_benchmark/vendor/PilotScope`,
at commit `440393d9bee75e6d33c3c41dd5bb8f15e9cba792`; clone the same repository
there and check out that commit if absent. Configure `tools.pg_bin` to
`$CARDEST_PG_PREFIX/bin`, `paths.pg_data` to a new directory, initialize it with
`init-price-pg`, and keep `postgres.native_port` distinct from the shared port.
Preserve the source commits and patch with any redistributed installation.
`paths.native_stats_source` selects the original STATS statistics export;
rebuild it with `price_statistics.py --output NEW_STATS_ARTIFACT` if needed.
The native workload needs raw IMDb CSVs as well as the canonical comparison data.

## Other numerical results in the write-up

| Reported section | Exact rerun commands (each heavy command under the lock) | Validation/source |
|---|---|---|
| Native Eigen build/inference table | `"$CARDEST_PYTHON" cpp/tools/benchmark_eigen_full.py DATASET` for each of the seven dataset names, then `"$CARDEST_PYTHON" cpp/tools/summarize_eigen_full.py` | `cpp/benchmarks/eigen_full/*.json`; worker checks synopsis, Python, saved-state and prediction parity; CTest Release suites |
| Empirical error certificates | `"$CARDEST_PYTHON" certification_study/run.py stats`, repeat for `imdb` and `financial`; then `"$CARDEST_PYTHON" certification_study/verify.py` and `"$CARDEST_PYTHON" certification_study/report.py` | Saved maps are required; all queries/pairs/assumptions/RMS JSON and CSVs retained. `verify.py` checks independent small-instance identities and interval coverage. |
| Partition-strategy ablation | `"$CARDEST_PYTHON" full_scale_benchmark/partition_ablation.py --output "$RUN/partition" --execution-repeats 1`; then `"$CARDEST_PYTHON" full_scale_benchmark/report_partition_ablation.py --input "$RUN/partition" --tex output/pdf/block_point_partition_ablation.tex` | Five strategies, seven datasets, seed 17, 8192 rows/table, K=64, 60-second execution limit; report validates dimensions, source/truth identity, common byte budgets, coverage and ratios |
| Secondary held-out/CC coverage/uncapped results | Included in the CC cohort commands and comparison reporters above | Odd-index accuracy is secondary; all-query results remain primary. No template independence is claimed. |

The Eigen/certificate historical workers have repository-relative output
directories and overwrite their derived outputs. Preserve those directories or
run them in a separate checkout with identical data/maps. They never replace
the source database or refit certificate maps. Their timing boundaries differ
from online baseline E2E and are documented in their own retained reports.

## Acceptance checklist

1. Audit the source selection and locked evidence before changes; retain originals.
2. Record OS, compiler, package freezes, engine versions, seeds, git commits and
   applied patches. Keep data, query and trained-artifact hashes with the run.
3. Verify exact full-query counts and original-entry-point/model parity. Preserve
   failures/unsupported queries rather than reporting a success-only full workload.
4. Include serialization, parsing and query-specific preparation in online CE;
   include online estimator/search work in shared E2E. Keep native executor-only
   and native LP-only numbers separate.
5. Charge the documented serialized state and preprocessing boundaries, including
   attributed source costs; unavailable costs remain unknown, never zero.
6. Apply the 300-second PRICE rule, regenerate paired per-query CC ratios, verify
   the PDF and visually inspect rendered pages. Historical cross-cohort ratios
   remain descriptive. No fresh performance claims follow from a docs-only audit.

## TKHist extension

See [TKHIST.md](TKHIST.md) for the pinned author-operator implementation, all-seven-dataset
commands, native transport validation, matched-subset reporting and server suite.
The new results and manuscript includes are separate from historical selected baseline rows.
