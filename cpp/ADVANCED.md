# Adjusted spectral preprocessing and optimized inference

The native implementation now includes source-profile collection, adjusted spectral
partitioning, uniform/block/attribute/workload sampling, strict allocation, and a
fast inference engine. The implementation is modular and has an independent NumPy
reference. The benchmark report is `benchmarks/advanced/report.txt`; raw predictions,
q-errors and timings are in the adjacent per-dataset JSON files.

## Preprocessing optimization (2026-10-31)

The newer [before/after report](benchmarks/preprocessing_optimized/report.txt)
measures the current implementation. Both partition builders now emit sorted
compact key/label arrays directly. Callers must use `PartitionMap::at()` and
`size()` rather than assume `assignments` contains the output.

Spectral nearest-center assignment adds center norms once, uses the numerical backend
vector minimum, and scans for the first qualifying center. This preserves the
existing strict or tolerance-based tie rule. Rank, training subset, iteration
limit, initialization, repair, and sampling are unchanged. Both spectral variants
produce bit-identical labels, projections and centers on all six datasets before
and after optimization, and labels match the independent NumPy implementation.

Original-STATS frequency construction fell from 13.74 to 4.22 ms (original Python:
6.55 ms). Degree-preserved spectral fitting improved 2.1–4.0x across six datasets.
These measurements exclude data loading, profile construction and sampling; they
must not be interpreted as whole-pipeline speedups. The original sklearn fitter
uses a different algorithm from the matching NumPy reference.

## Complete in-memory preprocessing benchmark (2026-11-02)

The [full preprocessing report](benchmarks/full_preprocessing/report.txt) supersedes
sums of individually timed kernels for end-to-end in-memory build costs. It times
`Preprocessor::build` itself, including source validation, domain statistics,
profiles, fitted compact maps, source-row block encoding, workload contexts,
stratum planning/allocation, row draws, retained-column materialization, and final
synopsis validation. Optional stage totals can be collected through its final
`std::map<std::string, double>*` argument; omitting it preserves the API's normal
behavior.

`tools/benchmark_full_preprocessing.py` runs each dataset serially and verifies the
native output against the independent Python pipeline. A second Python control
uses the historical NumPy sampler on the same newly fitted partitions; its random
draws differ. Neither Python comparator uses historical sklearn fitting. Budgets
are K64 and up to8,192 rows per table; configuration is degree-preserved spectral
plus workload-block sampling. One warmup precedes three measured builds.

Input ingestion/schema encoding, training-predicate extraction, benchmark fixture
I/O, output serialization, and inference-plan/cache setup are excluded on both
sides. The report lists the exact dataset/table scope. In particular, STATS is the
existing local snapshot, and full IMDb refers to the six JOB-light tables. No
claim of a CSV-to-ready-query timing or a full-schema benchmark is implied.

## Retained domain-index optimizations (2026-11-02)

The [new before/after report](benchmarks/index_optimized/report.txt) measures the
current implementation. `DomainIndex` collects occurrence counts into bounded
direct-address arrays when the integer span is compact, otherwise using hashing.
Sorted distinct keys preserve deterministic labels. The index is reused for
profiles and full-source block encoding; its dense position array is capped at
32 MiB per domain, with a transient count array capped at64 MiB. It is not retained
in the synopsis. Sparse signed64 domains, NULLs and floating-key conversion retain
the existing correctness rules.

Profiles read typed columns directly with one quantile scratch column, without a
full source-context matrix. Workload signatures use bounded direct labels or sort
only distinct hash keys. Validation dispatches once per column and skips redundant
integer finiteness scans. The fitter and inference kernels remain unchanged;
a tested transposed farthest-first layout was slower and was removed.

All seven real-data outputs are byte-identical to their pre-change synopses at the
same budgets/seed. The report includes full preprocessing and prepared inference
timings, source hashes and remaining stage costs. General sparse inference remains
a correctness fallback, not the recommended fast path for supported small scopes.

## Interfaces

| Header | Responsibility |
| --- | --- |
| `profiles.hpp` | Quantile context histograms, per-key degrees, attribute and workload codes |
| `spectral_partition.hpp` | `SpectralPartitioner`, fit options and trained model replay; implements `Partitioner` |
| `sampling_plan.hpp` | Coarsened stratum plans, proportional/square-root allocation, portable row selection |
| `preprocessor.hpp` | `Preprocessor::build`: compose these strategies into a retained `Synopsis` |
| `fast_estimator.hpp` | Shared encoded block columns, compiled query plans, dense count/broadcast kernels |

Implementation files are separately grouped under `src/preprocessing` and
`src/inference`. No Python interpreter is called by the native library. The numerical backend is Eigen on all supported operating systems, with no
external BLAS or Accelerate dependency.
See [PORTABILITY.md](PORTABILITY.md). Historical timings above used Accelerate.

```cpp
#include "cardest/preprocessor.hpp"
#include "cardest/fast_estimator.hpp"

cardest::PreprocessingConfig config;
config.spectral.blocks = 64;
config.spectral.rank = 16;
config.spectral.preserve_degrees = true;
config.spectral.protect_heavy = false;  // configurable; not always beneficial
config.rows_per_table = 8192;
config.context = cardest::SamplingContext::WorkloadBlock;
// Optional logical retained-byte cap, including validity and block-cache bytes:
config.max_retained_bytes = 32 * 1024 * 1024;

// source: complete TableSample objects, with weight one for every source row.
// domains: ordered domain names and ordered (table, column) roles.
// training: up to 24 local predicate conjunctions per table, from TRAINING queries.
auto result = cardest::Preprocessor{}.build(source, domains, config, training);
cardest::FastEstimator engine(result.synopsis);
auto plan = engine.prepare(query);
double estimate = plan.evaluate();
```

The synopsis must outlive the engine, and the engine must outlive its plans.
Treat both as immutable while evaluating. Plans keep pointers to shared cached
columns; they do not copy all source data per query. `evaluate()` rebuilds filtered
counts on every call; there is no query-answer cache.

For query-agnostic sampling, select `Block` or `BlockAttribute`. `Uniform` is also
available. A workload sampler without supplied training predicates reduces to
block sampling. Choosing a mode does not inspect query answers. The schema's
ordered roles determine block-tuple ordering. `attribute_order` optionally supplies
the original per-table projection order for cross-language parity; absent entries
use sorted column names. Preserve these orders when reproducing a run.

## Fitting and compatibility contracts

There are two distinct partition workflows:

1. **Native portable fitting.** Build square-root context profiles and scaled log
   degrees, compute an uncentered Gram eigensystem, retain up to 16 directions,
   and append normalized raw degrees after projection. Optionally protect the
   highest-frequency quarter of the blocks as singletons. Fit deterministic
   farthest-first/Lloyd centers on at most 32,768 evenly spaced tail keys, with
   at most 25 iterations; assign every key and repair empty clusters. This is a
   new fitting backend using the same profile/degree design, not a port of
   sklearn's randomized SVD and MiniBatchKMeans implementation. Near-equal
   squared-distance decisions use an explicit relative tolerance of `1e-10`
   and the first index. `tools/advanced_reference.py` independently implements
   the same backend and reuses features/embeddings rather than recomputing them.
2. **Historical compatibility.** Preserve an exported historical `PartitionMap`,
   or use `SpectralPartitioner::assign` with a fitted sklearn projection and
   centers. Floating-point nearest-center ties can change empty-cluster repair.
   `SpectralModel::label_overrides` records the original raw training-label
   decision at such ties, before repair, indexed by the original ordered domain
   rows. This is training-model metadata, not a correction based on query truth.
   The benchmark explicitly checks that each override is a numerical tie. On
   Financial's district domain, two such decisions were needed for one model.
   Replay with these decisions reproduces the historical labels exactly. Do not
   apply training-row overrides to a reordered or different key domain.

The existing sklearn experiment code and historical results were not overwritten.
The portable fitter is not claimed to return those historical partitions.
Consequently its historical-baseline q-errors can differ; its C++ and independent
Python versions are checked to return the **same new partitions and q-errors**.
Full IMDb's historical float32 maps are imported for controls, not refitted by the
new float64 path. New full-IMDb fitting is independently checked in float64.

## Sampling and memory

The stratum planner supports joint join-block tuples, crossing one selected
attribute, and crossing training-predicate truth signatures. It merges only
sampling labels until the number of strata is at most half the row budget.
Inference partitions are unchanged. It reserves one draw per stratum and fills
the budget using capped square-root allocation. Weights are exact `population /
draw_count` within each stratum. Proportional allocation remains available.

`draw_sample` uses SplitMix64, rejection-bounded integer draws, and a sparse partial
Fisher-Yates shuffle. The independent Python reference uses the same specified
integer operations; row IDs, ordering, weights, stratum populations and allocations
are checked exactly. This RNG is not NumPy PCG64 and does not promise historical
same-seed samples. Historical samples can still be imported unchanged.
`SampleBuilder` exposes the new allocation and portable-selection options while
retaining its original defaults for backward compatibility.

Deployed maps use sorted int64 keys and uint32 labels instead of tree nodes.
`PartitionMap::compact()` converts legacy construction maps, and `SynopsisIO`
loads compact maps. Use `PartitionMap::at()` for representation-independent lookup.
The new spectral builder produces compact maps directly at its output boundary.

The experiments hold `K=64` and at most 8,192 rows per table fixed. Their reported
array payload matches the preceding Python studies. Native validity masks require
up to one extra bit per retained column/row; `Preprocessor::retained_bytes` includes
those bits, weights, raw columns, compact maps and one block-ID cache per schema
role. `max_retained_bytes` rejects a synopsis that exceeds this logical cap; it
never silently changes partitions or samples. Container headers, capacity rounding,
query working arrays and training matrices are additional process memory. This is
not a strict RSS limiter or an out-of-core ingestion implementation.

## Inference optimizations

- Encode sampled join columns once and share int32 block IDs across queries.
- Resolve predicate columns at plan construction; dispatch the comparison and
  column type outside the row loop when building a predicate mask.
- Count into contiguous histograms, with separate zero-, one- and two-dimensional
  kernels; no per-row tree lookup or vector-key allocation.
- Broadcast dense factors over up to two query variables using contiguous loops,
  preserving joint counts and query-incidence normalization.
- Keep the general sparse evaluator for exact-key mode, larger scopes and dense
  working sets that exceed the configured entry cap.

SQL NULL rejection and mixed int64/double comparison semantics are shared with the
original evaluator, including keys above `2^53`. Inference parity includes reversed
bindings, all six comparisons, NULLs, empty padded blocks and exact-key fallback.
No performance improvement is claimed for the unchanged general sparse path.

## Verification and reproduction

```sh
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/build -j 4
ctest --test-dir cpp/build --output-on-failure

OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  multidataset_study/bc-env/bin/python cpp/tools/test_advanced.py

OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  multidataset_study/bc-env/bin/python cpp/tools/advanced_benchmark.py \
  stats financial imdb_1pct tpch_0.1 tpcds imdb_full \
  --seeds 17 29 43 --repeats 7
multidataset_study/bc-env/bin/python cpp/tools/summarize_advanced.py
```

The benchmark checks exact histogram/profile counts, native/Python fitted labels,
portable sampled rows/weights and final estimates. Native/Python estimates use
`rtol=1e-8, atol=1e-6`; floating-point summation need not be bitwise identical.
All fitting choices are fixed before evaluation. Even-indexed queries provide
training predicates; odd-indexed queries are held out, but can reuse predicates.
Reported low q-error is therefore not a guarantee for arbitrary unseen workloads.

The completed six-dataset run contains 8,475 matched estimates. In addition,
`tools/check_historical_replay.py` reconstructs the original NumPy samples and
checks 565 saved historical estimates without changing their partitions, and
the optimized engine passes all 705 original STATS block/exact-key fixture
comparisons. `benchmarks/advanced/validation.json` records checks and source hashes.
Release and undefined-behavior sanitizer tests both pass. The original ASan
initialization limitation described in the main README has not been reassessed.

Both inference paths receive prepared queries and cached block IDs. Parsing,
synopsis loading and native plan/cache construction are excluded from inference
and the latter is separately recorded. Preprocessing timings include profiles,
fitting, context construction, planning and selection, with the same Python
schema/ingestion driver; common loading/encoding and row materialization are not a
native end-to-end timing claim. The native `Preprocessor` API is covered separately
by integration tests. Python portable sampling uses a Python RNG loop; its speedup
must not be described as a same-draw speedup over historical NumPy sampling.
