# Literature-derived domain partition comparison

These implementations replace **only the shared key-domain partitioner** inside
our C++ point estimator. They do not reproduce the papers' complete estimators or
published experimental results. The user explicitly requested labelled adaptations
for methods that do not directly produce shared relational key partitions.

## Definitions fixed before measurements

Let `g(x)` be a key's total occurrence count across all columns of its domain,
`D(x,j)` its count in table/column role j, and `P(x)` the existing per-key marginal
attribute-bin counts (up to eight quantile ranges plus NULL, as in our estimator).
Keys are always retained exactly as int64 identities. Numeric key proximity does
not define any new grouping. Each domain has a cap of 64 nonempty groups.

| CLI strategy | Implemented construction | Transfer / adaptation |
|---|---|---|
| `degree_preserved` | Existing spectral embedding and clustering, with degree features retained | Our deployed partitioner, unchanged |
| `spectral` | Existing spectral embedding and clustering without appended degrees | Our plain spectral control, unchanged |
| `frequency` | Existing 16 heavy-key singletons and frequency-ordered equal-distinct-key groups | Our existing frequency control, unchanged |
| `serial_voptimal` | V-optimal(F,F): sort by `g`; exactly minimize sum of within-bucket squared frequency errors, weighted by distinct-key multiplicity | Classical frequency-serial histogram rule, applied to pooled domain counts |
| `end_biased` | Enumerate every allocation of K-1 singleton groups to the low/high ends of frequency order; choose minimum SSE for the remaining group | V-optimal end-biased(F,F), on pooled domain counts |
| `compressed` | Isolate largest frequencies exceeding total frequency/K, while leaving at least one tail group; split frequency-ordered tail by equi-sum frequency mass | Compressed(F,F) transfer; keys cannot be split across buckets, so exact equi-sum may be impossible |
| `maxdiff` | Split sorted `g` at the K-1 largest adjacent frequency gaps; stable key-order tie break | MaxDiff(F,F), on pooled domain counts; this is not MaxDiff(V,A) |
| `factorjoin_greedy` | Initial V-optimal bins for the largest-domain role using half the budget; process remaining roles, splitting high-variance bins by V-optimal dichotomy | GBSA algorithmic transfer from FactorJoin Appendix B; all keys in the shared union are represented, missing role occurrences are zero; integer remainder allocation is explicit in code |
| `characteristic_sets` | Keys with the same set of roles having positive counts share a bucket | **Relational role-set adaptation** of RDF characteristic sets. Table/column roles replace RDF properties. No attribute-value profiles or RDF star estimator are used |
| `sumrdf_typed` | For each role, sort positive-degree keys, create equal-distinct-key rank bins; group by the vector of bin IDs, with absence represented separately | **Typed-degree component adaptation** of SumRDF §5.1. Try 8,4,2,1 rank bins per role and retain the first that fits the cap. A domain supplies a fixed type, graph-partition component is constant. This is not the full SumRDF construction: no class inference, METIS, or MinHash refinement. If even role-presence signatures exceed K, fail explicitly |
| `mhist_profile` | MHIST-2 binary refinement: project feature points along each coordinate, find MaxDiff(V,F) gaps in projected frequencies, split the bucket/dimension with the largest gap | **Profile-space adaptation**: domain keys become feature points in `[log1p(D), log1p(P)]`, each coordinate divided by max(1, full-domain maximum log count). These are not the original tuples/attributes of the paper. Use at most 32,768 evenly spaced sorted-key positions to fit the split tree, then route every key through it |
| `stholes_profile` | Drill nested rectangular holes from exact counts for synthetic windows, retaining residual parent counts. If over budget, merge the parent/child pair minimizing integrated absolute density change | **STHoles-style profile-space adaptation**, using the same coordinates and bounded key subset as MHIST. There are 4K deterministic seeded one/two-coordinate windows; no benchmark-query feedback is used. New holes can adopt fully contained children; partially overlapping candidates are skipped. Only parent/child merges are implemented, not the original sibling-merge/candidate-shrinking machinery. Counts refer to fit keys, not SQL rows. This is not an execution of the original STHoles algorithm on the benchmark workload |

V-optimal uses exact weighted 1-D k-means dynamic programming, with the Monge
divide-and-conquer optimization, on distinct frequency values. Compressing equal
frequencies does not change the objective. If fewer than K frequency values exist,
deterministically split equal-frequency ties to use K groups at zero added loss.
Other strategies can legitimately use fewer than K groups. We do not invent
additional distinctions for characteristic sets or typed summaries. The report
records every domain's actual group count and sizes.

The MHIST and STHoles feature-space transfers and the SumRDF degree component
must not be cited as faithful full implementations of the original systems.
They are explicitly narrower experimental constructions inside our estimator.

## Sources

- Ioannidis and Poosala (1995), *Balancing Histogram Optimality and Practicality
  for Query Result Size Estimation*, https://doi.org/10.1145/223784.223841.
- Poosala, Ioannidis, Haas and Shekita (1996), *Improved Histograms for Selectivity
  Estimation of Range Predicates*, §§3–5,
  https://www.cs.cmu.edu/~natassa/courses/15-721/papers/p294-poosala.pdf.
- Poosala and Ioannidis (1997), *Selectivity Estimation Without the Attribute
  Value Independence Assumption*, §5, https://www.vldb.org/conf/1997/P486.PDF.
- Bruno, Chaudhuri and Gravano (2001), *STHoles: A Multidimensional Workload-Aware
  Histogram*, https://www.cs.columbia.edu/~gravano/Papers/2001/sigmod01b.pdf.
- Neumann and Moerkotte (2011), *Characteristic Sets: Accurate Cardinality
  Estimation for RDF Queries with Multiple Joins*,
  https://www.csd.uoc.gr/~hy561/papers/storageaccess/optimization/Characteristic%20Sets.pdf.
- Stefanoni, Motik and Kostylev (2018), *Estimating the Cardinality of Conjunctive
  Queries over RDF Data Using Graph Summarisation*, §5.1,
  https://www.cs.ox.ac.uk/boris.motik/pubs/smk18estimating-cardinality.pdf.
- Wu et al. (2023; preprint 2022), *FactorJoin*, Appendix B,
  https://arxiv.org/pdf/2212.05526.

## Controlled measurement protocol

- Seven existing dataset/workload snapshots: STATS 146, IMDb 1% 70, IMDb full 70,
  Financial 106, TPC-H .01/.1 53 each, TPC-DS 120: 618 query instances.
- Same K cap, 8,192 rows per table, seed 17, native inference implementation,
  SQL bag semantics, predicate implementation, and q-error convention throughout.
- Main track uses **uniform sampling** to keep the exact rows and weights fixed
  across partitions. SHA-256 checks assert sample identity, including NULLs.
  This deliberately differs from the existing workload-stratified deployment;
  its absolute q-errors should not be compared to old WA/CC headline results.
- No test predicates, selectivities, true cardinalities, query errors or fitted
  choice of winner enter partition construction. STHoles synthetic training is
  defined in advance and does not use executed test-query feedback.
- Each strategy is freshly built in a separate native process. Dataset workers
  load the canonical tables once and reuse one encoded input file. Jobs and
  datasets execute serially under the shared machine lock. Strategy order rotates
  across datasets. No archived estimates/timings substitute for new runs.
- CE times: two warmups, seven calls/query; report mean, median and P95 over the
  **per-query median** latency. Includes IR serialization, parsing, native plan
  preparation and evaluation; excludes loading the synopsis. Raw calls retained.
- Q-error: arithmetic mean, median and P95 over all successful queries, with
  `max(estimate,1)` / `max(truth,1)` flooring. Failures stay failures; coverage and
  false-zero counts are explicit. NumPy linear-interpolated quantiles are used.
- Partition-build time = domain-statistics collection + feature/profile building
  + fitting. Fitting alone and the full synopsis build are also recorded. Native
  stages exclude source ingestion, binary I/O, serialization and startup. Default
  is one construction/strategy (not a statistically stable build-time estimate);
  `--build-repeats` adds repeated builds, including them in the reported median.
- Synopsis size = actual complete native packed inference file and its count
  sidecar. Full key maps and sample columns/weights are charged; fitting profiles,
  trees and hole geometry are discarded after assigning all keys. Extra runtime
  encoded-column cache bytes are recorded separately. Same-sized full maps and
  samples naturally produce almost identical serialized sizes; no compression
  benefit is attributed merely to a simpler partition model.
- Every prediction is independently checked against the existing NumPy
  block-factor expression on the same samples/maps, outside the timing interval.
- Preserve raw results, build outputs, binary synopsis, sample audit, input and
  source SHA-256 values. These are a one-seed partition ablation, not a reproduction
  of a paper's original estimator and not a multi-seed robustness study.

## Reproduce

From the repository root:

```sh
cmake -S cpp -B cpp/build-historical -DCMAKE_BUILD_TYPE=Release -DCARDEST_EIGEN_INCLUDE_DIR=cpp/dependencies/eigen-3.4.0
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py cmake --build cpp/build-historical --parallel 4
ctest --test-dir cpp/build-historical --output-on-failure
CARDEST_BUILD_DIR=cpp/build-historical PYTHONHASHSEED=0 PYTHONPYCACHEPREFIX=/tmp/cardest_historical_pycache multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/historical_partition_comparison.py --output full_scale_benchmark/results/historical_partitions_optimized_20261124 --build-repeats 2
```

Use a fresh output directory if code/configuration changes. Completed datasets
can be resumed only if the source/configuration hashes still match. Use
`--report-only` to regenerate the CSV/Markdown from preserved evidence. No
manuscript tables, historical baselines or evidence locks are overwritten.
