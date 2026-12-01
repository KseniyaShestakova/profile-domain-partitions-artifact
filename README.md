# Profile-based domain partitions for cardinality estimation

Our [**full technical report**](docs/technical_report.pdf) includes the proofs of all the theorems.

Reproduction code and saved EC2 measurements for **Profile-Based Domain
Partitions for Cardinality Estimation**. The public paper calls our method
**Profile-based Partitioning (PP)**; code and historical JSON retain the method
identifier `conditional` and the older label CC. These denote the same method.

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
