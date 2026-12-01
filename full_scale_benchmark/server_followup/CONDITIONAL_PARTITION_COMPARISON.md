# Partition comparison with conditional counts

This is the requested follow-up to the fixed-uniform-sample partition diagnostic.
All 12 existing partition strategies are freshly fitted on the same seven datasets
and used inside our existing **budgeted conditional-count** estimator. The C++
partition algorithms, conditional-count builder, selection policy, block-stratified
fallback sampler, predicate evaluator and inference code are unchanged. Strategy
definitions and explicitly limited adaptations are in HISTORICAL_PARTITIONS.md.

## Fixed experiment configuration

- At most 64 blocks/domain, 8,192 fallback sample rows/table, seed 17.
- Use the `conditional_budget` backend for **every** partitioner. This builds
  exact block-conditional counts from full source tables, compacts key mappings
  to fallback sample keys, and selects joint summaries or low-cardinality
  marginals using the existing data-only bytes-per-source-row policy.
- Unsupported tables, predicates or scopes use the existing block-stratified
  weighted sample. Sampling policy, row budgets and seed are fixed; actual rows
  vary with the partition. Do not claim fixed-row or pure partition isolation.
- The per-dataset byte cap is the prior 8,192-row block synopsis size, taken from
  `results/block_only_comparison_20261106/<dataset>/ours/result.json`:

| Dataset | Synopsis cap, bytes |
|---|---:|
| STATS | 5,034,034 |
| IMDb 1% | 1,729,961 |
| IMDb full | 31,766,321 |
| Financial | 2,113,003 |
| TPC-H .01 | 1,112,950 |
| TPC-H .1 | 3,168,362 |
| TPC-DS | 6,368,558 |

Every strategy receives the same cap within a dataset, not the same realized
summary size or coverage. Report selected tables/marginals, supported atom counts,
fallback usage, false zeros, and actual deployed bytes. Summaries only answer local
counts; partition smoothing in join inference remains an approximation.

## Measurements and verification

- All 618 canonical queries: 146 STATS, 70 each IMDb snapshot, 106 Financial,
  53 each TPC-H scale, 120 TPC-DS. No truth labels or evaluation predicates are
  used to choose partitions or summaries.
- Three native constructions per strategy, seven timed CE calls per query after
  two warmups. Serial workers under the shared benchmark lock, with strategy
  order rotated across datasets. Fresh estimates, not archived predictions.
- Report arithmetic mean, median and linearly interpolated P95 q-error, using
  `max(estimate,1)` and `max(truth,1)`. CE aggregates per-query median latencies.
  CE includes IR serialization, parsing, preparation and evaluation; excludes
  synopsis loading. All raw calls and predictions are preserved.
- Partition build includes domain statistics + profiles + fitting. Also report
  fitting alone, conditional-count construction, and total native synopsis build.
  Native stages exclude source file I/O, process startup and serialization.
- Synopsis size is the packed deployment file plus conditional-count sidecar,
  including fallback samples and partial key maps. Runtime caches are separate.
- Verify every deployed joint count/marginal/total against independent SQL
  grouping over full source tables, outside timing. The full maps from the prior
  uniform diagnostic are used only to independently check deterministic partition
  fitting and SQL grouping. Source/workload/native-binary hashes must match;
  retained key assignments and full-domain block sizes must agree. These maps
  do not supply partitions or predictions to the fresh native build.
- Check every estimate and its supported-atom count against the independent
  NumPy hybrid factor reference, including exact summaries and weighted fallback.
- Preserve prior uniform measurements and their PDF. Create a separate CC report
  and PDF, with measured values rounded to three decimals and decimal commas.

## Run

Use the existing isolated `cpp/build-historical` build (the native implementation
is unchanged):

```sh
CARDEST_BUILD_DIR=cpp/build-historical PYTHONHASHSEED=0 PYTHONPYCACHEPREFIX=/tmp/cardest_historical_pycache multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/historical_partition_conditional.py --output full_scale_benchmark/results/historical_partitions_conditional_20261124 --build-repeats 2
```

Completed runs resume only with matching configuration, source/workload and code
hashes. Failed evidence is not overwritten. `--report-only` regenerates CSV and
Markdown tables. This is a one-seed comparison under a fixed deployment policy;
it does not establish multi-seed robustness or reproduce the original papers'
complete systems.
