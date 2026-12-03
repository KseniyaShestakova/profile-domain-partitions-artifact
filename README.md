# Profile-based domain partitions for cardinality estimation

Our [**full technical report**](docs/technical_report.pdf) includes the proofs of all the theorems.

The complete [LaTeX source](docs/latex/main.tex),
including the appendix, bibliography, document class, style and figures, is bundled.
With [Tectonic](https://tectonic-typesetting.github.io/) installed, check and build it:

```bash
python3 scripts/build_paper.py --check
python3 scripts/build_paper.py --install
```

The build resolves standard TeX packages/fonts through Tectonic (network access may
be needed on its first run), runs bibliography/reference passes, and rejects missing
local dependencies or unresolved references. `--install` updates the technical
report and its verification metadata. On macOS it runs under
`caffeinate`. Build logs and a dependency receipt are written to `.paper-build/`.

Reproduction code and saved EC2 measurements for **Profile-Based Domain
Partitions for Cardinality Estimation**. The public paper calls our method
**Profile-based Partitioning (PP)**; code and historical JSON retain the method
identifier `conditional` and the older label CC. These denote the same method.

## Main cardinality estimator code

The estimator is implemented in **C++ under [`cpp/`](cpp/)**. Python loads data,
invokes preprocessing and inference, and connects the estimator to the experiment
harness. The main algorithms run in the C++ library.

| Component | Important files | Purpose |
|---|---|---|
| Preprocessing pipeline | [`preprocessor.cpp`](cpp/src/preprocessing/preprocessor.cpp), [`preprocess_benchmark.cpp`](cpp/tools/preprocess_benchmark.cpp) | Construct the synopsis; the command-line driver applies the selected partitioning, conditional-summary and sampling configuration. |
| Profiles and profile-based partitions | [`profiles.cpp`](cpp/src/preprocessing/profiles.cpp), [`spectral_partition.cpp`](cpp/src/preprocessing/spectral_partition.cpp) | Construct attribute-context profiles and fit the profile-based, degree-preserving domain partitions used by PP. |
| Conditional summaries and fallback samples | [`conditional_counts.cpp`](cpp/src/preprocessing/conditional_counts.cpp), [`sampling_plan.cpp`](cpp/src/preprocessing/sampling_plan.cpp), [`sample.cpp`](cpp/src/preprocessing/sample.cpp) | Build and query conditional summaries, allocate samples, and retain sampling weights. |
| Online inference | **[`fast_estimator.cpp`](cpp/src/inference/fast_estimator.cpp)** | Prepare query-specific inference plans and estimate cardinalities using conditional summaries or weighted samples. |
| General factor inference | [`estimator.cpp`](cpp/src/inference/estimator.cpp), [`factor_builder.cpp`](cpp/src/inference/factor_builder.cpp), [`factor_evaluator.cpp`](cpp/src/inference/factor_evaluator.cpp) | Construct and evaluate factors, including the general inference path used when the fast kernel does not apply. |
| Synopsis storage | [`synopsis_io.cpp`](cpp/src/preprocessing/synopsis_io.cpp) | Read and write the inference state. |
| Public C++ interfaces | [`cpp/include/cardest/`](cpp/include/cardest/) | Query, synopsis, configuration, preprocessing and inference types; start with [`query.hpp`](cpp/include/cardest/query.hpp), [`preprocessor.hpp`](cpp/include/cardest/preprocessor.hpp) and [`fast_estimator.hpp`](cpp/include/cardest/fast_estimator.hpp). |
| Python adapter and native bridge | **[`Ours` in `local.py`](full_scale_benchmark/adapters/local.py)**, [`native_bridge.cpp`](cpp/tools/native_bridge.cpp) | The Python adapter runs preprocessing and loads an inference session; the bridge exposes the C++ estimator through a C ABI called with Python `ctypes`. |

For a first read, start with `Ours` to follow the experimental entry point,
then `preprocessor.cpp` for synopsis construction and `fast_estimator.cpp` for
online estimation. Follow `profiles.cpp` and `spectral_partition.cpp` for the
paper's partitioning method. Alternative partitioning strategies for the
ablation are implemented in
[`historical_partition.cpp`](cpp/src/preprocessing/historical_partition.cpp).

The call path is: Python `Ours.estimate()` → native `ce_session_estimate()` →
C++ `FastEstimator`, with general factor inference as a fallback. The
[`cpp/tests/`](cpp/tests/) directory contains correctness tests. DuckDB
cardinality injection and execution are integrated separately in
[`native_optimizer.py`](full_scale_benchmark/native_optimizer.py) and
[`native_duckdb/`](full_scale_benchmark/native_duckdb/).

## Getting started

```bash
git clone https://github.com/KseniyaShestakova/profile-domain-partitions-artifact.git
cd profile-domain-partitions-artifact
python3 scripts/reproduce.py restore
python3 scripts/reproduce.py verify
```

The current paper snapshot and figure/table mapping are recorded in
[review/current_paper.json](review/current_paper.json). Its main evaluation uses
STATS-CEB (146 queries), IMDb-JOB-light (70), Financial (106), and SKEW (64).
Both the CE scatter plots and E2E comparisons use **WanderJoin 10 ms**, and
**PostgreSQL 19** is the displayed PostgreSQL baseline. The separate 1 ms,
100 ms and PostgreSQL 16.15 measurements are retained for supplemental analysis.

## Reproduce the paper figures without running experiments

```bash
python3 -m venv .plots-env
.plots-env/bin/python -m pip install -r full_scale_benchmark/figures/ce_tradeoff/requirements.txt
.plots-env/bin/python scripts/reproduce.py figures --font-dir /path/to/Linux-Libertine
```

Install the original **Linux Libertine** fonts (regular and bold), or point
`--font-dir` at their TTF/OTF directory. No substitute is silently selected.
PDF, SVG, and PNG files are written to each figure package's `generated/`
directory. This command reproduces all five numbered paper figures, their
shared legends, and the separate per-dataset heatmaps. LaTeX snippets and input
JSON are included alongside the Python renderers. Generate Tables 3–6 and an optional plan-agreement table
with `python3 scripts/reproduce.py tables` (standard library only). See
[REPRODUCING.md](REPRODUCING.md) for the exact map and measurement definitions.

## Rerun the experiments on a server

Use a dedicated Ubuntu 24.04 x86-64 host; the measured reference host was AWS
EC2 `r7a.8xlarge` in Stockholm (32 vCPUs, 256 GiB advertised RAM, 200 GiB gp3).
Native query execution and numerical-library settings use one thread. Jobs
run sequentially under the shared benchmark lock. Leave the host otherwise idle.

```bash
python3 scripts/reproduce.py setup
bash scripts/launch_tmux.sh
```

The setup installs pinned dependencies and builds the patched DuckDB, native
estimator, XDB and PostgreSQL tools. The tmux pipeline runs smoke checks, fresh
baseline models, separate end-of-dataset PP controls, partition and sampling
ablations, TrueCard, and WanderJoin 1/10 ms. The original baseline campaign
includes WanderJoin 100 ms. No trained model substitutes for a fresh build.
Allow substantial time and storage for all baseline models and intermediates.
The public pipeline does not provision AWS resources or stop your machine.

Monitor with `tmux attach -t paper-experiments` or
`tail -f server_runs/pipeline/pipeline.log`. Your client can disconnect.
Individual stages and resume behavior are documented in REPRODUCING.md.

## Preserved results and provenance

- `full_scale_benchmark/figures/`: plot code and the exact selected server points.
- `output/server/ec2-validation/`: original server summaries, compact per-query
  timings/plans, and all 44 raw partition records.
- `output/server/wanderjoin-final/`: all eight raw 1/10 ms result files in a
  checksummed archive, its receipt, and a comparison with historical PP/100 ms.
- `review/verify_server.py`: recomputes the new WanderJoin statistics, checks
  frozen query identities and all timed-repetition contracts, and verifies the
  figure inputs against the selected measurements.
- `review/verify_export.py`: independently checks the older saved partition and
  ten-seed evidence. These historical cohorts are separate from the EC2 cohort.
- `data/`: checksummed chunks restoring the preserved input data and published
  PRICE checkpoint. `review/unpack_data.py` validates before restoring files.

Verification of archived evidence is distinct from measuring fresh performance.
Compiler, package and font versions can affect timings or rendering; compare
fresh cohorts consistently rather than expecting byte-identical timings.
Source/software/data pins and upstream licensing remain applicable. Eigen
headers retain their license files; baseline sources are fetched from their
pinned upstream repositories. No license for third-party data is superseded.
