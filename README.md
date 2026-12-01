# Profile-based domain partitions: reproduction artifact

Our [**full technical report**](docs/technical_report.pdf) includes the proofs of all the theorems.

Code and preserved numerical evidence for **Profile-Based Domain Partitions for
Filtered Join Cardinality Estimation**, matching the paper snapshot identified
by SHA-256 in [review/paper.json](review/paper.json). This export includes the
November 25 partition, PostgreSQL and ten-seed updates. No author PDF, Git
history, local credentials, virtual environments or compiled binaries is included.

## Start here

Download the complete repository ZIP through the anonymous review page and
extract it. Work from the extracted root. Python 3.9+ is needed for the artifact
utilities. CMake 3.20+ and a C++20 compiler are needed for the native estimator.

```sh
python3 review/unpack_data.py
python3 review/verify_export.py
cmake -S cpp -B cpp/build-historical -DCMAKE_BUILD_TYPE=Release \
  -DCARDEST_FETCH_EIGEN=OFF -DCMAKE_DISABLE_FIND_PACKAGE_Eigen3=ON \
  -DCARDEST_EIGEN_INCLUDE_DIR="$PWD/cpp/dependencies/eigen-3.4.0"
cmake --build cpp/build-historical --parallel 4
ctest --test-dir cpp/build-historical --output-on-failure
```

`verify_export.py` verifies shipped source/evidence hashes and independently
recomputes the 84 displayed Table 6 statistics from 11,760 saved query estimates,
plus all 756 raw partition-comparison values from 7,416 estimates.
It retains the explicitly selected repeat of one interrupted Financial build;
both the original and replacement build records are included. Verification
does not claim new benchmark timings.

`unpack_data.py` verifies every chunk and restored input against SHA-256 and
refuses to overwrite changed files. The chunks contain the preserved CSV/ASC
inputs, encoded databases, partition maps and published PRICE checkpoint needed
by the supplied loaders. Allow at least 10 GB free disk for initial extraction;
training additional baseline models requires more storage. Inputs retain their
upstream provenance and usage conditions; see dataset READMEs and manifests.

## Dependencies and baseline reruns

The pinned Ubuntu x86-64 installer is
[full_scale_benchmark/server/setup_linux.sh](full_scale_benchmark/server/setup_linux.sh).
Read it before running: it installs OS packages with sudo, creates separate
Python 3.9/3.12 environments, fetches pinned upstream baseline sources and builds
isolated database engines. It does not start benchmarks.

```sh
bash full_scale_benchmark/server/setup_linux.sh
export CARDEST_PYTHON="$PWD/.server/legacy/bin/python"
export CARDEST_STATISTICS_PYTHON="$PWD/.server/statistics/bin/python"
export CARDEST_REPRO_CONFIG="$PWD/.server/reproduction.json"
export CARDEST_BUILD_DIR="$PWD/cpp/build-historical"
export PYTHONHASHSEED=0 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 NUMBA_NUM_THREADS=1
"$CARDEST_PYTHON" full_scale_benchmark/server/runner.py audit
"$CARDEST_PYTHON" full_scale_benchmark/server/runner.py run \
  --suite main --output server_runs/main
"$CARDEST_PYTHON" full_scale_benchmark/server/runner.py run \
  --suite tkhist --output server_runs/tkhist
```

The server manifest is an **older baseline cohort**, not the entire latest
paper. It preserves SQL/truth pairs, seeds, model settings and historical
reference rows; the commands above train fresh baseline models. Run the newer
campaigns below for the additions to the current paper. Do not combine new
timings with historical timings as if they were one measurement cohort.

## Current-paper experiment map

| Results | Driver | Saved evidence |
|---|---|---|
| Historical main baselines, CC and WA | `full_scale_benchmark/server/runner.py` | `output/pdf/vldb_paper/conditional_paper_sources.json`; `full_scale_benchmark/server/manifest.json` |
| Eleven displayed CC partition strategies (twelve raw strategies) | `full_scale_benchmark/historical_partition_conditional.py` | `full_scale_benchmark/results/historical_partitions_conditional_20261124` |
| Serial V-optimal baseline, CE and shared-engine execution | `full_scale_benchmark/serial_voptimal_baseline.py` | `full_scale_benchmark/results/serial_voptimal_baseline_20261124` |
| Native PostgreSQL CE and shared-engine execution | `full_scale_benchmark/postgres_baseline.py` | `full_scale_benchmark/results/postgres_native_fixed_20261125` |
| TKHist | `full_scale_benchmark/reproduction/run_tkhist.py` | `full_scale_benchmark/results/tkhist_authorpaths_20261123` |
| Filtered frequency providers, ten seeds | `full_scale_benchmark/count_providers_ten_seeds.py` | `full_scale_benchmark/results/count_providers_ten_seeds_20261125/comparison_selected.json` |
| WA partition ablation, appendix | `full_scale_benchmark/partition_ablation.py` | `full_scale_benchmark/results/partition_ablation_20261106` |

Use new output directories for all measurements:

```sh
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/historical_partition_conditional.py \
  --output fresh_runs/cc_partitions
"$CARDEST_PYTHON" full_scale_benchmark/serial_voptimal_baseline.py \
  --output fresh_runs/serial_voptimal
"$CARDEST_PYTHON" full_scale_benchmark/postgres_baseline.py \
  --output fresh_runs/postgres
"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py \
  "$CARDEST_PYTHON" full_scale_benchmark/count_providers_ten_seeds.py \
  --output fresh_runs/ten_seeds
```

The partition and ten-seed campaigns require their source fixtures and
deterministic reference partitions from the preserved partition campaign. Run
`"$CARDEST_PYTHON" full_scale_benchmark/reproduction/benchmark_exclusive.py
"$CARDEST_PYTHON" review/prepare_fixtures.py` after unpacking inputs if these are absent.
The above commands use the supplied original numerical code and independent
NumPy references; they write complete per-query results and timing repetitions.

Detailed timing scopes, coverage, adapted-baseline labels and 300-second PRICE
censoring rules remain in [full_scale_benchmark/REPRODUCING.md](full_scale_benchmark/REPRODUCING.md),
[full_scale_benchmark/server/README.md](full_scale_benchmark/server/README.md),
[full_scale_benchmark/HISTORICAL_PARTITIONS.md](full_scale_benchmark/HISTORICAL_PARTITIONS.md),
[full_scale_benchmark/POSTGRES_BASELINE.md](full_scale_benchmark/POSTGRES_BASELINE.md)
and [full_scale_benchmark/TKHIST.md](full_scale_benchmark/TKHIST.md).
Some historical documentation refers to older paper layouts. The table above
and the exported final table sources/audits select this snapshot.

## Anonymization and evidence

`review/export_provenance.json` records original and exported hashes separately.
Author identifiers, local path prefixes and explicit hard-coded source roots
were changed during export. Two campaign portability fixes rebase selected
paths and permit rebuilt binaries to have different hashes while still checking
every fitted partition against the archived maps. Numerical algorithms and
measurements are unchanged.
Historical result paths beginning `/artifact/` denote the original checkout;
the export verifier rebases them into this checkout. Older validators that
require the original absolute paths, original text-file hashes, original
binaries, trained models or identified PDF are historical preservation checks
and are not the entry point for this export. Fresh runs record their own hashes.

The server input/reference hash inventory is updated for the anonymized bytes;
the original manifest is retained separately in `review/` for provenance.
The old server jobs and numerical settings are preserved. The identified PDF
is replaced in the server's artifact check by `review/paper.json`.

The native estimator was compiled from this export and all six CTest suites
passed on macOS/Apple Silicon. A full clean Linux installation and the entire
multi-baseline campaign have not been rerun for this release. Historical wall
times depend on hardware and scheduling and are not bitwise reproducibility
targets. Saved evidence verification and fresh measurement are separate steps.

## Third-party software

Eigen 3.4.0 headers retain their upstream copyright notices and license files.
External baseline code is fetched from pinned upstream repositories; its
licenses and author attribution remain applicable. Dataset provenance remains
in the supplied dataset manifests and READMEs.
