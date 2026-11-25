# Native cardinality estimator

C++20 with portable Eigen spectral linear algebra on macOS, Linux and Windows.
See [PORTABILITY.md](PORTABILITY.md) for portable builds and backend trade-offs. The native library has
no Python dependency; Python supplies independent references and fixture export.
The adjusted spectral/sampling implementation and optimized inference API are
documented in [ADVANCED.md](ADVANCED.md). Current matched-input measurements are in
[the advanced report](benchmarks/advanced/report.txt), with newer partition-fitting
measurements in [the preprocessing optimization report](benchmarks/preprocessing_optimized/report.txt). The older measurements below
describe the initial sparse implementation, which remains a correctness fallback.

The Eigen-only full-build, inference and accuracy results are in the
[Eigen report](benchmarks/eigen_full/report.md). The earlier
[domain-index report](benchmarks/index_optimized/report.txt) used Accelerate.

## Modules

| API | Responsibility |
| --- | --- |
| `Partitioner` / `FrequencyPartitioner` | Replaceable partition construction; common `PartitionMap` output |
| `SpectralPartitioner` / `Preprocessor` | Adjusted spectral fitting, contexts and the weighted sampling pipeline |
| `SampleBuilder` | Uniform or stratified sampling from an in-memory full table, strict global row budget, inverse-probability weights |
| `Column`, `TableSample`, `Synopsis` | Typed columnar storage, validity masks, weights, domain maps |
| `SynopsisIO` | Validated versioned text save/load |
| `PreparedQuery` | Parser-independent table aliases, local predicates and variable bindings |
| `FactorBuilder` | Shared filtering and weighted counting; configurable exact-value/block grouping |
| `FactorEvaluator` | Sparse factor multiplication and variable elimination |
| `Estimator` | Query checks, factor construction, normalization and evaluation |
| `FastEstimator` | Shared block-column caches and dense inference, with general sparse fallback |

Headers are in `include/cardest`; implementation files are grouped under
`src/preprocessing` and `src/inference`. No global mutable state or query-result
cache is used. A synopsis can be shared as const data; evaluation owns its working
storage. The fast engine shares immutable encoded columns across prepared plans.

The optional `PreprocessingConfig::historical_partition` selects literature-derived
frequency, role-signature, GBSA, MHIST and STHoles partition experiments. See
[strategy definitions and transfer limitations](../full_scale_benchmark/HISTORICAL_PARTITIONS.md).
The isolated comparison build is `build-historical`; original builds and archived
measurements are preserved. `cardest_historical_tests` checks V-optimal against
an independent exhaustive optimizer and verifies partition/sampling integration.

## Build and test

From the repository root:

```sh
cmake -S cpp -B cpp/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/build -j 4
ctest --test-dir cpp/build --output-on-failure

PYTHONHASHSEED=0 PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python cpp/tools/verify_python.py
```

The exporter requires the existing Python estimator's NumPy, pandas, DuckDB and
sqlglot environment, the packaged STATS CSVs, and saved preview results. It
recreates the historical table order and samples before exporting. It verifies
every Python block estimate against the historical result before C++ is run.
Use `--skip-export` to reuse the exported immutable inputs.

`verification.json` records results and fixture hashes. Ignored `fixtures/`
contains complete domain assignments, original sample columns, weights, prepared
queries, expected values, and per-query CSV comparisons. Verification covers:

- 146 STATS block estimates per seed, for seeds 17, 29 and 43 (438 total).
- 89 exact-key star controls per seed (267 total), independently joined in Python
  on those same samples.
- Tolerance `abs(cpp-python) <= 1e-6 + 1e-8*abs(python)`. Floating-point reduction
  order differs, so equality is numerical, not bitwise.

Native tests include hand-computed joins, filters, NULLs, triangle cycles,
ternary factors, integer values above 2^53, serialization, sample budgets,
explicit unsupported-case errors, and 50 randomized comparisons against an
exhaustive four-variable factor oracle.

For address/undefined-behavior checks:

```sh
cmake -S cpp -B cpp/build-sanitized -DCMAKE_BUILD_TYPE=Debug -DCARDEST_SANITIZERS=ON
cmake --build cpp/build-sanitized -j 4
ctest --test-dir cpp/build-sanitized --output-on-failure
```

Validation on the development Mac: release tests and undefined-behavior-only
sanitizer tests passed. The combined address/undefined sanitizer executable
stalled during AddressSanitizer initialization, both inside and outside the
sandbox, and was interrupted. AddressSanitizer coverage is therefore pending;
the build option above is retained for a compatible host. The successful
undefined-behavior-only configuration used:

```sh
cmake -S cpp -B cpp/build-ubsan -DCMAKE_BUILD_TYPE=Debug \
  -DCMAKE_CXX_FLAGS=-fsanitize=undefined \
  -DCMAKE_EXE_LINKER_FLAGS=-fsanitize=undefined
cmake --build cpp/build-ubsan -j 4
ctest --test-dir cpp/build-ubsan --output-on-failure
```

## Estimator semantics

Each table alias contributes a conditional weighted-count factor. All local
predicates are evaluated on the same sampled row before counting. In block mode,
keys are mapped using the domain's `PartitionMap`; in exact-value mode, original
integral values are retained. Both modes execute the same accumulation kernel.
For a variable appearing in `d` table factors, block mode adds a unary factor
`block_size^(1-d)`. Empty blocks are omitted. The evaluator sums the product of
all factors via variable elimination. Exact-value mode does not add this
normalization, but still has sampling error when the input is sampled.

Schema join domains must be assigned consistently by the caller. Table-local
comparisons support `=`, `!=`, `<`, `<=`, `>`, `>=` with numeric or microsecond
timestamp literals. NULL comparisons never pass. Keep int64 IDs as integer
columns; floating-point keys must be finite, integral and in int64 range.
The old Python code converts IDs to floats; exporting cannot recover precision
already lost there. Fresh native inputs preserve int64 values.

The sparse evaluator supports arbitrary factor scopes, cycles and disconnected
components. An entry-count limit raises an error rather than silently switching
estimators. This is a per-factor entry limit, **not** a process-memory bound.
Sparse factor-map nodes and join indexes have additional overhead. The fast path
uses dense kernels for up to two query variables; larger scopes retain this
general sparse evaluator.

Currently rejected: repeated variables within one atom and sampled self-joins.
Full-data self-joins are allowed (the point model can still have smoothing bias).
There is no SQL parser, string predicate engine, DISTINCT projection estimator,
or outer/non-equi join support. A thin ctypes bridge supports the new parity tests;
there is no packaged Python extension. The SQL frontend remains the
existing Python compiler, and its two-variable restriction limits the STATS
fixtures; native synthetic tests exercise larger scopes separately.

## Preprocessing choices

Frequency partitioning gives the most frequent keys singleton blocks and groups
the frequency-ordered remainder; numeric key order breaks ties. The policy
matches the STATS reference construction, but a strategy's own partition output
is not substituted for the imported maps in the inference parity experiment.

The original default sampling policy reserves one row per stratum, then assigns remaining capacity
proportionally with largest-remainder allocation. It rejects budgets smaller
than the number of strata. This deliberately enforces a strict budget; it does
not reproduce the older Python approximate-budget allocation or NumPy RNG.
Same-seed native samples need not equal Python samples. Fixed-input parity uses
exported Python samples, never newly sampled native rows. Reproducibility of
`std::shuffle` is within a fixed C++ library/toolchain, not promised across all
platforms.

## Interchange format

Names are double-quoted. `CARDEST_SYNOPSIS_V1` is followed by a domain count.
Each domain has name, block count, assignment count, block sizes, and `(int64 key,
block ID)` pairs. Then follows a table count. Each table has name, sample count,
population count, column count, and row weights. Each column has name, `I` or `F`,
then one `(validity bit, value)` pair per row. Invalid values are saved as zero.

`CARDEST_QUERIES_V1` is followed by a query count. Each query has an ID, mode
(`0` block, `1` exact), Python estimate, variable count, atom count, and domain
names. Each atom has a table name, key count and predicate count; keys are
`(column, variable ID)`, predicates `(column, operator ID, I/F, literal)`.
Operators 0 through 5 are equal, not-equal, less, less-equal, greater, greater-equal.
This format is for trusted local experiments, not an untrusted-input service.

## Next steps

1. Streaming, spillable frequency collection and bounded-memory sampling.
2. Columnar binary persistence and schema metadata.
3. Sparse/dense kernels and reusable workspace, profiled against this reference.
4. Broader SQL frontend and explicit semantics for currently rejected cases.
5. Matched native/Python timing, then full IMDb and other datasets.

## Timing benchmark

The initial matched-input STATS timing run is in `benchmarks/report.txt`, with
raw repetitions in CSV files and aggregates in `benchmarks/summary.json`.
The initial sparse, map-based C++ core was **slower** than the NumPy reference on
this workload; numerical parity does not imply performance parity.

After generating fixtures and building the release executable:

```sh
PYTHONHASHSEED=0 PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python cpp/tools/benchmark_python.py
cpp/build/cardest_benchmark cpp/fixtures cpp/benchmarks/cpp_inference.csv inference
cpp/build/cardest_benchmark cpp/fixtures cpp/benchmarks/cpp_preprocessing.csv preprocessing
multidataset_study/bc-env/bin/python cpp/tools/summarize_benchmark.py
```

Run these serially on an otherwise idle host. Both inference paths receive
prepared queries and the same sampled rows/weights/partitions. Preprocessing
compares partition construction from collected frequencies and materialization
of the same selected rows. Full native sampling is reported separately because
its allocation, RNG and output samples differ. Input ingestion and frequency
collection do not yet have a native pipeline to compare. The Python benchmark
also creates native-endian binary scratch inputs in ignored `fixtures/`; recreate
them on the target host rather than moving them between architectures.

### Conditional filtered-count backend

`ConditionalCounts` (`include/cardest/conditional_counts.hpp`) is an optional
exact local-count provider for `FastEstimator`. `build_conditional_counts`
consumes full unweighted source tables and the already fitted shared partitions;
it never accepts workload predicates. It aggregates joint integral attribute
tuples by block, retains low-cardinality marginal indexes for fast single-column
filters, and keeps the original sample for unsupported predicates/scopes.
The estimator's normalization and factor multiplication are unchanged.

Deployed `PartitionMap::complete=false` maps contain only fallback sample keys.
Their `block_sizes` still refer to the entire original domain. Code must not
recompute domain sizes from a partial map. V1 interchange remains readable; V2
records partial-map status and loads a `.counts` sidecar with portable
little-endian arrays. Summary construction requires complete preprocessing maps.

The `conditional` option on `cardest_preprocess_benchmark` emits this deployed
V2 synopsis. Its reported `base_synopsis_logical_bytes` is the pre-conversion
sample/map footprint; actual deployment storage is the size of the synopsis
plus its sidecar, charged and budget-checked by the benchmark adapter. See the
full-scale benchmark README for the reproducible IMDb experiment and independent
full-data validation. The existing sampler remains the default.
