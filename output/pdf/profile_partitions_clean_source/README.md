# Clean paper with integrated Serial V-optimal baseline

## SKEW preprocessing, PostgreSQL, construction, and sampling updates

Tables 2, 5 and 6 include SKEW, and Table 3 includes its freshly measured
standalone PostgreSQL 16.15 row. Table 2 uses saved first native constructions
and each adapter's recorded model size/build boundary; PostgreSQL reports
ANALYZE time with isolated catalog storage unavailable. Table 5 uses the saved
three-build medians for the eleven Table 4 strategies.

Table 6 adds ten paired sampling seeds for CC+sampling, 8,192-row sampling,
and a larger byte-matched sampler: 30 constructed synopses and 1,920 query
estimates on the same fixed SKEW data. Its sampling seeds do not regenerate
the dataset. All estimates and CC summaries were independently verified.
Evidence: `skew2_study/frequency_ten_seeds_20261127/` and
`skew2_study/results_20261126/postgres_supplement_20261127/`.

After earlier helpers, run `full_scale_benchmark/integrate_skew_costs_clean_paper.py`
to reproduce these additions from saved evidence. It also refreshes the SKEW
baseline report and preserves all preceding numerical rows. Sources/PDF are
backed up in `before_skew_costs_20261127/`; selected values and hashes are in
`skew_costs_integration_audit.json`. Rebuild and run
`verify_skew_costs_clean_paper.py` with the bundled document Python.

## SKEW partition strategies in Table 4

Table 4 also includes the fixed SKEW dataset for exactly the same eleven
displayed CC partition strategies as the real-data panels. Fresh evidence is in
`skew2_study/partitions_20261126`: 11 synopses, 704 independently checked
query estimates and 4,928 timed CE calls. The comparison uses the identical
historical native binaries, a shared 885,573-byte cap, 64 blocks, 8,192 fallback
rows/table, seed 17, three builds, and seven calls after two warmups.
Its IR-to-estimate latency and one-error-per-query quantiles match Table 4's
protocol; SKEW's Table 3 panel includes the common SQL frontend and pools its
repetitions. No original Table 4 row is changed; Tables 3 and 5 are retained.

Run `python3 full_scale_benchmark/integrate_skew_partitions_clean_paper.py`
after the earlier integration helpers. `skew_partition_integration_audit.json`
records selected hashes and values. Use the bundled document Python for
`verify_skew_partitions_clean_paper.py` after compilation. The source/PDF
before this addition is preserved in `before_skew_partitions_20261126/`.

## SKEW dataset

Table 1 includes the fixed SKEW configuration (seed 17, rho 0.95, beta 0.5):
three 61,095-row tables, 183,285 rows total, 4.20 MiB numeric value payload,
and 64 queries. A separate generation subsection is in `skew_generation.tex`.
Table 3 retains the original panels and adds a continued SKEW panel, including
the original greedy200 and optimized greedy100 FactorJoin rows, three single-call
Wander Join budgets, and explicit PRICE/PostgreSQL coverage. Its SQL-to-estimate
timing scope is documented separately from the historical cohorts. Preprocessing
is now reported in Table 2; no SKEW E2E results are inferred or added.

After previous table generators, run
`python3 full_scale_benchmark/integrate_skew_clean_paper.py`, then rebuild the
PDF. The helper rederives the displayed values from saved per-query evidence
and checks them against the SKEW-2 reports; `skew_integration_audit.json`
records the selected source hashes and values. Original source/PDF files are
preserved in `before_skew_20261126/`. This update does not rerun benchmarks.

Build with `tectonic main.tex`. The preprocessing, accuracy, partition-ablation and shared-engine timing comparisons include Serial V-optimal (F,F) with CC. Dataset-summary tables have no estimator rows. Original baseline display values are read from the preserved clean PDF; no new experiment is run. Partition comparisons label the CC/WA difference explicitly. E2E ratios are paired to the exact historical CC sources and are descriptive across cohorts.

Regenerate these sources with `full_scale_benchmark/integrate_serial_voptimal_baseline.py` using the bundled document Python. Raw fresh evidence: `full_scale_benchmark/results/serial_voptimal_baseline_20261124`.


## P99 update

The clean manuscript now includes P99 alongside median/P95 in Table 3 q-errors,
Table 4 partition ablations, all shared-engine timing phases and paired ratios, and
corresponding numerical prose. Existing displayed values and successful-query
subsets are retained. P99 uses linear interpolation at (n-1)*0.99 over the same
saved query-level measurements. No experiments are rerun.

After running the integration generator above, run
`full_scale_benchmark/add_p99_clean_paper.py` with the bundled artifact Python,
then `tectonic --keep-logs main.tex`. The P99 generator uses the immutable
`p99_before_20261124/` snapshots as its base and records all 477 added statistics
and 122 raw-result source hashes in `p99_audit.json`. Changes to the base manuscript
should be reconciled explicitly before replacing those snapshots.

The shared-engine timing table has separate absolute-time and paired-ratio panels for each dataset.
Tables are fitted to available width without enlarging them, avoiding page-height
overflow. `p99_pdf_validation.json` records final value and visual checks.
The original PDF is preserved one directory up as
`profile_partitions_clean.before_p99_20261124.pdf`.
The server reproduction manifest remains a frozen historical cohort; it is not
refrozen by this formatting/statistic update.


## TKHist baseline

TKHist is included in the preprocessing, accuracy and shared-engine timing comparisons from the validated saved campaign
`full_scale_benchmark/results/tkhist_authorpaths_20261123` (seven configurations,
602 successful CE/E2E queries out of 618 attempts). No new experiment is run.
The text documents the author-operator schema transfer, fixed parameters,
timing boundaries, and TPC-DS store-key construction failures (104/120 successful
queries). Accuracy quantiles use successful queries; the text also compares
TKHist and CC on the identical 104-query TPC-DS subset. Table 5 ratios are paired
to the exact historical CC measurement sources used in this clean manuscript,
with cross-cohort interpretation retained. The P99 augmentation generator now
adds these rows and records all TKHist raw-source hashes and paired ratios in
`p99_audit.json`. TKHist is a separate estimator and is not a partition ablation
column in Table 4.

## Standalone PostgreSQL CE

After the generators above, run
`full_scale_benchmark/integrate_postgres_clean_paper.py --results full_scale_benchmark/results/postgres_native_fixed_20261125`,
then rebuild with `tectonic --keep-logs main.tex` and run
`full_scale_benchmark/verify_postgres_clean_paper.py` using the bundled document
Python. Regenerating P99/TKHist resets the generated sources, so reapply the
PostgreSQL integration afterward. The original pre-PostgreSQL sources and PDF
are preserved separately; no historical result records are modified.

PostgreSQL appears in the preprocessing and accuracy comparisons, external reference
columns in the partition ablations, and both absolute timing and paired-ratio panels of the shared-engine timing table.
It is explicitly an external reference rather than a partition variant. The
campaign reports native ANALYZE time but leaves isolated catalog storage
unavailable. See `full_scale_benchmark/POSTGRES_BASELINE.md` for configuration,
timing boundaries, validation and reproduction. The new integration audit and
PDF validation are `postgres_integration_audit.json` and
`postgres_pdf_validation.json`.


## Twelve-strategy CC partition comparison

The clean paper includes two additional logical tables, continued by dataset:
`cc_partition_accuracy_tables.tex` reports mean CE latency and mean/median/P95/P99
q-error; `cc_partition_cost_tables.tex` reports median partition build, CC build,
full synopsis construction times and packed serialized state in MiB. They cover
exactly the 12 requested strategies on all seven datasets (84 rows per table,
7 416 strategy-query results). This is the saved conditional-count campaign,
not the uniform-sampling or exact-count oracle diagnostic.

Regenerate with `full_scale_benchmark/add_cc_partition_tables_clean_paper.py`.
The P99 generator also reapplies these tables when their audit file exists.
Then compile with `tectonic --keep-logs main.tex`. The original source/PDF before
this insertion is preserved in `before_cc_partition_tables_20261125/` and the
sibling `profile_partitions_clean.before_cc_partition_tables_20261125.pdf`.
The appendix uses separate performance and construction/size tables and retains
all outliers and the explicit transfer/adaptation labels.

`cc_partition_tables_audit.json` records source hashes, all 756 numeric values,
raw derived rows and metric definitions; `cc_partition_comparison.csv` retains
full precision. `verify_cc_partition_tables_clean_paper.py` independently checks
quantiles and timings against the raw records, preserves the existing manuscript
outside the insertion, and checks PDF text. `cc_partition_tables_validation.json`
also records rendered-page checks after visual review. The memory measure is
serialized inference state plus the CC sidecar; resident or peak memory was not
isolated by this campaign. No new benchmark is run, and the historical server
manifest is not refrozen.


## Display policy: plain spectral removed

`partition_display_policy.json` records the requested presentation change:
plain spectral is omitted from every manuscript table (including the WA ablation),
and `frequency + heavy keys` is shown without the `Ours:` prefix. The controlled
CC comparison displays 11 strategies on seven datasets: 77 rows in each logical
table. Its source campaign still contains all 84 original runs; raw archived
measurements have not been changed or rerun.

`full_scale_benchmark/apply_partition_table_display.py` applies this idempotently
after table generation. The P99, CC-table and PostgreSQL integration generators
reapply it when the policy exists. It also filters the companion manuscript CSV.
The source/PDF before this display change is preserved in
`before_partition_display_20261125/` and the sibling PDF backup. Existing metric
values remain unchanged. The CC and P99 verifiers check the displayed subset.

## TPC tables moved to the appendix

The main-body dataset, preprocessing/storage, accuracy/CE-latency and partition
ablation tables now show STATS-CEB, IMDb 1%, full IMDb and Financial. Their TPC-H
SF 0.01, TPC-H SF 0.1 and TPC-DS SF 1 portions are in Appendix B, in
`tpc_tables.tex`. Table labels and cross-references are retained or linked to the
new appendix tables. The shared-engine timing and CC-strategy tables were already
in the appendix and retain all seven configurations.

`full_scale_benchmark/move_tpc_tables_to_appendix.py` performs the idempotent
split. `tpc_appendix_policy.json` makes the display-policy generator reapply it
after regeneration. The original full sources and PDF are preserved in
`before_tpc_appendix_20261125/` and the sibling PDF backup. Raw results are
unchanged, and no experiments are rerun.

For the final split layout, run `full_scale_benchmark/verify_tpc_appendix.py`
using the bundled document Python. It checks all 841 original displayed data
cells across the two locations, unchanged pre-existing appendix tables, and
physical table pages against the main-body/appendix boundary. Earlier flat-layout
verification records remain historical; `tpc_appendix_validation.json` records
the final relocation and PDF checks. Compile with
`tectonic --keep-logs --keep-intermediates main.tex` so current page labels are
available to the verifier.


## CC partition tables in the main body

Both CC strategy tables, their definitions and measurement notes now appear in
the main results subsection `Partition Strategies with Conditional Counts`,
before End-to-End Evaluation and before the appendix. All continued dataset
panels are flushed there. The earlier appendix copy is removed. Other TPC tables
remain in their existing appendix section. No table source or measurement changed.

Run `full_scale_benchmark/move_cc_partition_tables_to_main.py` after generation;
`cc_tables_main_policy.json` makes display-policy and TPC relocation regeneration
retain this placement. `verify_cc_tables_main_body.py` checks unchanged table-source
hashes and verifies that every continued CC table page precedes the proofs appendix.
The pre-relocation sources and PDF are preserved in `before_cc_main_body_20261125/`
and the sibling PDF backup. `cc_tables_main_validation.json` records final page
locations and visual checks.

## Workload-aware sampling appendix

The WA method description, seven-dataset preprocessing/size and CE results, historical WA partition ablations, and WA shared-engine timings/ratios are in `wa_appendix_tables.tex` (Appendix C). WA rows have been removed from all mixed baseline tables, including their TPC and E2E appendix portions. The eleven-strategy CC partition comparison remains in the main body. Original TeX and PDF are preserved in `before_wa_appendix_20261125/` and the sibling `profile_partitions_clean.before_wa_appendix_20261125.pdf`.

`full_scale_benchmark/move_wa_results_to_appendix.py` applies this layout policy; the display-policy generator invokes it on regeneration. `verify_wa_appendix.py` validates all 294 relocated numeric cells, unchanged remaining baseline/CC rows, and physical appendix placement. Use it together with `verify_cc_tables_main_body.py`; older validators assume the superseded mixed WA tables and original ablation location. No benchmark rerun or measurement change was needed.

## TPC panels of the CC partition comparison

Tables 4 and 5 now contain only the four real-data datasets (44 strategy/dataset rows each). The 33 TPC rows per table are in separate Appendix B Tables 9 and 10, generated from `tpc_cc_partition_accuracy_tables.tex` and `tpc_cc_partition_cost_tables.tex`. `move_cc_tpc_tables_to_appendix.py` maintains this split; the main-body relocation policy invokes it during regeneration. The original pre-split sources are in `before_cc_tpc_appendix_20261125/`. `verify_cc_tables_main_body.py` checks both physical locations and exact row preservation, including all 693 numeric cells across both sections. The WA appendix remains separate and unchanged.

## Filtered frequency estimation strategies

The former local-count-provider section now compares `CC+sampling` and
`Sampling only` on STATS-CEB, IMDb 1%, full IMDb and Financial. The latter is the
former Block configuration; its rows are removed from the earlier baseline,
preprocessing and E2E comparison tables, including the TPC appendix. TPC datasets
are not included in the new provider table. WA remains in its separate appendix.

Run `python3 full_scale_benchmark/update_filtered_frequency_section.py` **after**
other clean-source generators, then rebuild with
`tectonic --keep-logs --keep-intermediates main.tex`. The generator verifies the
selected source-result hashes and matched query identities, computes mean CE and
mean/median/P95/P99 q-error from saved query records, and retains compact state
from the preserved paper comparison. Build times use the first native
`metrics.preprocessing_seconds` from the hash-verified source records, including
domain statistics, profiles, fitting, sampling, materialization and optional
conditional summaries. Source encoding, startup, serialization/loading and later
offline compaction are excluded. Separate first-build measurements retain run
variation in shared stages.
No experiments are rerun. `filtered_frequency_audit.json` records all 56 numeric
values and source hashes. Prior source/PDF files are preserved in
`before_filtered_frequency_20261125/`. Older validation records describe their
historical layouts; `filtered_frequency_validation.json` covers this update.

### Matched-memory revision

`filtered_frequency_policy.json` selects the fresh four-dataset campaign in
`full_scale_benchmark/results/memory_matched_count_providers_20261125`.
`integrate_memory_matched_frequency.py` integrates that evidence and is reapplied
by `update_filtered_frequency_section.py` when the policy exists. The prior
unequal-size comparison is preserved in `before_memory_matched_frequency_20261125/`.

Run the campaign with the preserved Eigen build and shared machine lock:

```sh
CARDEST_BUILD_DIR=cpp/build-historical PYTHONHASHSEED=0 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/memory_matched_count_providers.py --output full_scale_benchmark/results/NEW_OUTPUT
```

CC uses the previous summary policy and 8,192 fallback rows/table. Sampling-only
common per-table caps are chosen by serialized bytes alone, filling at least
99.9% of CC's deployed size without exceeding it. Full domain block sizes,
packed masks, weights, partial key maps and count sidecars are included equally;
RSS and runtime caches remain excluded. The resulting caps are 8,366, 9,084,
127,742 and 9,168 for STATS-CEB, IMDb 1%, full IMDb and Financial.

Three final builds per method alternate order after calibration. The table
reports the median native construction plus native deployment-map compaction;
source I/O/encoding, startup, serialization/loading and calibration are excluded.
CE uses both packed states resident, two warmups and seven timed calls per query
with alternating method order, then averages per-query medians. This is a fresh
cohort, not a mixture of historical CC latency and new sampling latency.
All 784 estimates are independently checked in NumPy. Sampled-key assignments
and full block sizes match the preserved deterministic partitions, and all 392
CC estimates reproduce the prior cohort. Query errors never guide byte allocation.

Verify the matched-memory integration with the bundled document Python:
`full_scale_benchmark/verify_memory_matched_frequency.py`. It recomputes all 56
displayed values from the evidence, checks equal-budget fills, verifies all three
final states are byte-identical within each method, preserves the manuscript
outside this section, and checks PDF compilation. Visual review of the final
comparison and following page is recorded in the validation JSON files.

### Three rows per dataset in Table 6

The table now restores the two original rows (CC+sampling and Sampling only),
including their historical native construction and CE times, and adds
`Sampling only (larger budget)` from the fresh matched-memory campaign. The
frozen `before_memory_matched_frequency_20261125/filtered_frequency_audit.json`
provides the restored values; its SHA-256 is locked in the display policy.
The fresh CC control remains in the campaign evidence and is not substituted
for the original CC table row. Additional build times use the median of three
native constructions including compaction; original rows retain the first native
build excluding the later compaction pass. The discussion identifies cross-cohort
timing limitations. Verification now checks all 12 rows and 84 displayed values,
including exact restoration of the original eight rows. No experiments are rerun
for this presentation change.

### Ten-seed Table 6 experiment

The current Table 6 supersedes the single-seed values in all three rows per
dataset. Every approach/dataset is measured with ten distinct seeds:
17, 23, 41, 53, 67, 79, 97, 109, 127, 149. The same seeds are paired across
CC+sampling, Sampling only (8,192 rows/table), and Sampling only (larger budget).
All four real datasets are retained; TPC is excluded from this experiment.

Reproduce into a new output root with the preserved native build:

```sh
CARDEST_BUILD_DIR=cpp/build-historical PYTHONHASHSEED=0 multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/count_providers_ten_seeds.py --output full_scale_benchmark/results/NEW_OUTPUT
```

This executes 120 measured synopsis constructions and 11,760 full-query estimates.
For each seed, the larger sampler is calibrated solely by bytes against that
seed's CC state, filling at least 99.9% without exceeding it. Calibration is
excluded from the final build timing. Final build order rotates among methods.
Each measured build includes native construction and native deployment-map
compaction; source I/O/encoding, startup and serialization/loading are excluded.
All three states are resident for CE, with rotated method order, two warmups,
and seven timed calls per query. Per-query median times are averaged per run.
All estimates are independently checked in NumPy; fitted partitions and full
block normalizers match the same preserved deterministic reference.

Every displayed column is the arithmetic mean of ten **per-run statistics**.
In particular, median, P95 and P99 are computed over the workload separately in
each run and then averaged; query predictions are not averaged before computing
q-error, and quantiles are not pooled across seeds. Native build time, serialized
MiB and mean CE are likewise averaged across the ten runs. The protocol, raw
query estimates/timings, per-seed allocations and per-configuration summaries are
preserved with the campaign. The verifier also emits means, standard deviations
and ranges in `aggregate_statistics.json` alongside the raw evidence.

`filtered_frequency_policy.json` selects the completed campaign, and
`integrate_count_providers_ten_seeds.py` updates the table and discussion.
The existing integration entry points dispatch to it when that policy selects
`ten_seeds`. Run `verify_count_providers_ten_seeds.py` with the bundled document
Python after compilation to check all 84 displayed values, all 120 run metrics,
11,760 query estimates, seed identities, state sizes/hashes and memory matching.
Sources/PDF from before this update are preserved in
`before_ten_seed_frequency_20261125/`.

The selected ten-seed report is `comparison_selected.json`. It retains the
identical-state diagnostic build for Financial / seed 97 / larger-budget sampling,
as requested after the interrupted measurement. Only this construction time is
replaced; the deployed state, CE timings and q-errors are unchanged. Its selected
Financial construction mean is 0.1784901707 s. `comparison.json`, the original
299.962016541 s measurement, and all raw run files remain unchanged.
`diagnostic_selection.json` records the replacement paths and hashes;
`construction_outlier.json` preserves the investigation. The verifier checks
identical state and count-sidecar hashes, identical native build arguments apart
from output paths, and the selected arithmetic mean. The PDF explicitly notes
that one interrupted Financial build was repeated.

## Related work

`related_work.tex` is included immediately after the introduction as Section 2. It has six
family subsections: histograms/statistics, sampling, sketches, learned estimators
(data-driven and query-driven together), pessimistic bounds, and hybrid methods.
It describes and cites every evaluated external baseline and all eleven
partition constructions in Tables 4/5, distinguishing the literature-derived
adaptations from complete original systems and from our proposed partitioner.
Each family has limitations, and the closing subsection explicitly states the
method's histogram and sampling inspiration.

Nine bibliography entries were added; existing entries and experiment tables
are preserved. A cross-reference labels the existing spectral-partition
subsection. The enlarged bibliography uses natural column flow to avoid a
balancing overflow. `related_work_validation.json` records source references,
baseline/partition coverage, citation resolution, content preservation and visual
review. The ten-seed Table 6 verifier remains applicable and permits only this
explicit related-work insertion, its local cross-reference and bibliography
column-flow adjustment outside the experiment section. Prior source, bibliography
and PDF are preserved in `before_related_work_20261125/`.

## Reduced-scale IMDb appendix

The main evaluation now reports three real datasets. All five main-body IMDb 1% table portions and their discussion are preserved in `imdb_pilot_appendix.tex`; existing appendix results are unchanged. Main counts exclude this configuration. Raw evidence is unchanged. After earlier regeneration, run `full_scale_benchmark/move_imdb_pilot_to_appendix.py` last, then rebuild with `tectonic --keep-logs --keep-intermediates main.tex`. Backups: `before_imdb_appendix_20261125/`.
