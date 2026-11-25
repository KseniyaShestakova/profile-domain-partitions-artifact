# TKHist comparison

The selected run is `results/tkhist_authorpaths_20261123`. The earlier
`results/tkhist_20261123` contains a preliminary single-domain STATS run and is
retained for history; it is not used in either manuscript or the server reference.
`results/tkhist_20261123_bridge` is also superseded: it used an invalid all-role
dominant-path construction and was stopped during full IMDb construction.

This experiment transfers the authors' histogram operators to the seven
canonical datasets and all 618 unchanged SQL/truth pairs. It is an original-source
schema transfer, not a claim to reproduce every capability described in the paper.

- Paper: [Li et al., CIKM 2025](https://arxiv.org/abs/2510.15368).
- Source: [qingzma/dhist](https://github.com/qingzma/dhist), `JOB-light`,
  commit `db211d21b252d163cabeb8aea65cb3380969a093`, Apache-2.0.
- Configuration: 200 equally spaced grid edges (199 join intervals), top-k 10,
  non-CDF filter histograms, upstream categorical threshold 200, 4,000 dominant
  items per path: the three published STATS paths, the published IMDb movie path,
  or one maximal path per transferred domain (first declared role per table). No answer-label tuning.
- Data: the existing common loader; original categorical encodings and NULLs.
  Predicate column names are construction metadata. Predicate literal values
  and query answer labels do not select histogram parameters or dominant keys.
- Transport: `adapters/tkhist.py` builds upstream column/container objects from
  the loader's DataFrames, supplies aligned domain ranges, and constructs native
  `Domain`/`SingleTablePushedDownCondition` objects from compiled predicates.
  This bypasses hard-coded timestamp conversion in the upstream SQL parser.
  Corrector dictionaries use the same last non-NULL attribute value per key as
  the upstream trainer, and the query operator retains `Id`/`id` PK recognition.
- Scope guard: `EngineTopK.query` divides two-domain estimates by the literal
  91976 and exits for more domains in both published branches. The wrapper marks
  queries with more than two domains or no unique bridge unsupported. For two
  domains, it retains the original product formula with the bridge table row
  count supplied as schema metadata (91,976 for STATS posts).
  Key predicates and `!=` are also explicit unsupported cases. Histogram build
  exceptions, invalid numeric results, missing correction state, and query or
  execution failures are retained, never replaced by another estimator.

Run locally (legacy environment plus KDEpy 1.1.12 and normflows 1.7.3):

```sh
MPLCONFIGDIR=/tmp/cardest-mpl-cache XDG_CACHE_HOME=/tmp/cardest-cache \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/benchmark_exclusive.py \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/run_tkhist.py \
  --output full_scale_benchmark/results/tkhist_authorpaths_20261123
```

Use a fresh output directory for changed code/settings. Existing complete
datasets are skipped; interrupted datasets are guarded by implementation hashes.
The runner checkpoints per-query observations. Build/reload wall time is kept
separate from estimator construction time. Construction excludes source/executor
loading and Python imports; serialized inference state bytes include metadata.
Worker interpreters fix `PYTHONHASHSEED=0` to preserve reproducible native
set-to-list join-key ordering. One CE warmup and three timed calls per query, then three common left-deep
Plan+CE/DuckDB executions, with one numerical thread and a 60-second execution
cap. The same exclusive machine lock as other benchmarks is held throughout.

After all seven runs:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/validate_tkhist.py \
  --output full_scale_benchmark/results/tkhist_authorpaths_20261123
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/report_tkhist.py \
  --output full_scale_benchmark/results/tkhist_authorpaths_20261123
```

Validation checks the pinned unmodified upstream source, transport estimates
against the native query driver on a small fixture, pickle reload, all 618
frozen identities, repetitions and result/state/source checksums. The report
generates `comparison.json`, `comparison.csv`, `report.md`, and the TKHist LaTeX includes for both
manuscripts. Block/WA/CC accuracy is recomputed on the identical successful
TKHist subset for each dataset. Historical Block/WA/CC times remain a separate
cohort; paired timing ratios are descriptive. Missing estimates never enter
q-error quantiles. Results are not silently promoted over existing baselines.

The Linux server package includes a dedicated `--suite tkhist`; see
[server/README.md](server/README.md). It builds fresh state at the same pinned
settings and retains resource diagnostics, failures and coverage.

`comparison.json` and `comparison.csv` are the manuscript aggregates: E2E uses
the mean of per-query median repetitions. The runner's interim `metrics.csv` is
a progress summary using per-query means across repetitions; it is not the
source of the manuscript timing table. All raw repetitions remain in result JSON.
