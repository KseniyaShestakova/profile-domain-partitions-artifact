# EC2 PP speed-up heatmaps

Generate eight heatmaps from the bundled server-result summaries. No EC2 access
or experiment rerun is needed. The default inputs reproduce the current public paper.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python plot.py --font-dir /path/to/linux-libertine-fonts
```

Omit `--font-dir` if Linux Libertine is already available to Matplotlib.
Use `--output DIRECTORY` to choose the output folder (default: `generated/`).
All eight figures are emitted as PDF, SVG and PNG, plus `plotted_values.json`.

Columns, left to right:

1. GM (geometric-mean) baseline/PP speed-up across all matched queries.
2. GM baseline/PP speed-up on that baseline's queries with a plan different
   from PP. The small `n` annotation is the size of this subset.
3. P95 of the all-query baseline/PP speed-up ratios, not P95 of times and not
   the different-plan subset's P95.

A ratio above 1 favors PP. E2E includes fresh all-connected-subplan CE/transport,
native planning and DuckDB execution. Each query uses the median of three timed
repetitions; warmups are excluded. Each timed-out repetition contributes 120 s.
Non-timeout failures are excluded. IMDb FactorJoin sampling has 69/70 coverage.
The missing original STATS native-DuckDB timeout plan is supplied by the later
native control; original capped timings are preserved.

Serial v-optimal is excluded, consistent with the earlier plot selection.
E2E shows all other completed baseline rows; no-plan-difference cells are gray.
Execution-only figures omit rows with zero plan differences, and include the
TrueCard wherever it has a nonempty different-plan subset.
This means Financial omits the oracle, BayesCard, DeepDB relationship and
the historical 100 ms WanderJoin from its execution heatmap. The selected 10 ms row has one different plan on Financial and is included. Oracle E2E is not comparable because
exact counts were prepared offline. Its execution ratios use the fresh paired
PP reference; the remaining ratios retain the main campaign's PP reference.

Color encodes log2(speed-up), with white at 1. The negative and positive color
ranges have separate slopes; read the annotated values and colorbar rather
than comparing saturation below/above 1. Limits are common across datasets
within each metric: 0.5–512 for E2E and 0.5–8 for execution. Exact values and
provenance SHA-256 values are in `server_results.json`.

## Merged E2E heatmap

```sh
.venv/bin/python plot_merged_e2e.py --font-dir /path/to/linux-libertine-fonts
```

This writes `cc_e2e_speedups_all_datasets.{png,pdf,svg}` with common baseline
rows, four three-column dataset groups, and bold vertical separators. The
200-bin FactorJoin row uses greedy for STATS/Financial/SKEW and fixed_start_key
for IMDb. The DeepDB RDC row uses the recorded interpreted implementation for
each dataset (IMDb source key: `deepdb_python`). Missing dataset-specific
variants and empty different-plan subsets are gray, not assigned speed-up 1.

## Merged execution-only heatmap

```sh
.venv/bin/python plot_merged_execution.py --font-dir /path/to/linux-libertine-fonts
```

This writes `cc_execution_speedups_all_datasets.{png,pdf,svg}` using the same
row alignment and separators, plus the TrueCard. Each dataset's
three cells are gray when that comparator has no plans different from PP,
matching its exclusion from the individual execution-only heatmap. In
particular, the Financial oracle block is gray. All non-gray values are checked
against the individual execution heatmaps; oracle ratios use their fresh PP
reference, while baseline ratios retain the original campaign reference.

Gray annotations now distinguish `n/e` (not evaluated for that dataset) from
`all plans coincide` (evaluated, but no query has a physical plan different from
PP). In merged execution figures this latter label spans the suppressed
three-cell block; in E2E it labels only the undefined different-plan GM cell.

The current paper uses WanderJoin 10 ms and PostgreSQL 19, and labels the
conditional-count method PP. Raw identifiers and filenames remain stable.
`plot_plan_agreement.py` produces Figure 4 and its shared legend;
`plot_partition_qerrors.py` produces Figure 5. These are included in
`scripts/reproduce.py figures`.
