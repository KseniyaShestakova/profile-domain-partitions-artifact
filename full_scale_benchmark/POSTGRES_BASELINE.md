# Standalone PostgreSQL cardinality estimation

The `postgres` adapter uses native PostgreSQL EXPLAIN estimates without PRICE,
learned models, workload training or an answer cache. Each fresh campaign creates
new isolated schemas in the project's PostgreSQL instance on port 55432. No
existing tables or schemas are overwritten or dropped.

The common normalized input values, inferred integer/float column types, NULLs,
compiled COUNT SQL and recorded truths are shared with the other baselines.
Integer-valued predicate constants are emitted as integer literals (`2` rather
than `2.0`) to avoid PostgreSQL implicitly casting BIGINT columns to NUMERIC and
losing their statistics. Fractional literals are unchanged. Both the canonical
SQL identity and the semantically equivalent explained SQL are retained.
Each table is freshly loaded and analyzed. Configuration is fixed before results
are observed: statistics target 100, no extended statistics, no indexes or key
constraints, parallel query disabled, JIT disabled. ANALYZE uses PostgreSQL's
native random sampling; seed 17 is the common driver seed and does not promise
identical native ANALYZE samples across fresh builds. Exact version and settings,
statistics exports, all distinct explained SQL/plans, implementation hashes and
table population checks are retained.

Automatic maintenance is disabled on benchmark tables before COPY. Explicit
ANALYZE constructs a fixed statistics snapshot. Both pg_stats and relation
cardinality/page metadata are verified identical after CE/E2E; saved full-query
estimates must also equal their repeated subplan estimates. Earlier decimal-cast
and auto-analyze diagnostic campaigns are preserved but explicitly excluded.

CE reads `Plan Rows` from the input to the final COUNT aggregate. Reading the
aggregate's output would incorrectly return one. Every call performs a new
EXPLAIN, including optimizer subplans; retained plans are evidence, never an
inference cache. Timings include SQL serialization, local connection transport,
server planning and decoding. One warmup precedes three timed calls per query.

E2E uses the existing shared left-deep DP optimizer and DuckDB executor, three
repetitions and a 60-second execution cap, with exact result and physical order
checks outside timing. It is not native PostgreSQL optimizer/executor E2E.
Failures/timeouts remain failures; aggregates use successful cases and paired
ratios use identical SQL/truth instances against the clean paper's historical CC
cohort. Cross-cohort ratios are descriptive.

Preprocessing reports per-table ANALYZE time. Database loading is measured
separately. Native statistics occupy shared system catalogs; isolated deployed
storage and resident memory are unavailable. The JSON statistics export is
diagnostic and is not reported as a deployed synopsis size.

## Reproduce

Start the isolated PostgreSQL server as described in README.md. Optionally set
`CARDEST_POSTGRES_PG_DSN` (default `dbname=postgres host=/tmp port=55432`). Run:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/postgres_baseline.py \
  --output full_scale_benchmark/results/postgres_native_NEW
multidataset_study/bc-env/bin/python full_scale_benchmark/validate_postgres_baseline.py \
  --output full_scale_benchmark/results/postgres_native_NEW
```

The campaign acquires the common exclusive benchmark machine lock and runs
datasets serially in separate workers. Existing evidence is never overwritten.
Use `--datasets tpch_0.01 --limit 2` only for smoke checks, in a separate output
directory. Limited campaigns cannot pass the full paper validation.

## Clean paper

After the existing Serial V-optimal/P99/TKHist generation, integrate the validated
campaign, verify independently, and rebuild in the clean-source directory:

```sh
python full_scale_benchmark/integrate_postgres_clean_paper.py \
  --results full_scale_benchmark/results/postgres_native_fixed_20261125
python full_scale_benchmark/verify_postgres_clean_paper.py --values-only
cd output/pdf/profile_partitions_clean_source
tectonic --keep-logs main.tex
```

Use the bundled document Python for the independent PDF verifier (NumPy and
pypdf). Run `verify_postgres_clean_paper.py` without `--values-only` after building.
The first integration preserves the previous sources and PDF. It adds PostgreSQL
to preprocessing Table 2, accuracy Table 3, external reference columns in Table 4,
and both timing/paired-ratio panels in Table 5. Old numeric comparison cells are
verified unchanged. Table 4 explicitly labels PostgreSQL as an external pipeline,
not a native partition ablation. Table 1 is dataset metadata and has no estimators.
