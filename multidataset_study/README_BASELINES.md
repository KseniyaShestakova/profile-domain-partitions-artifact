# Fresh FactorJoin and BayesCard pilots

These runs use the exact reduced datasets and SQL in the accompanying multi-dataset pilot:
* IMDb: the 1% movie-key subdatabase, six numeric projections, all 70 published JOB-light queries (62 nonempty).
* TPC-H SF 0.01 and 0.1: all 53 distinct custom join-count queries, five templates (51 nonempty per scale). These are NOT the official 22-query TPC-H workload.

`prepare_baselines.py` projects workload-relevant columns, encodes dates as integer days and market segments as integer labels, and checks **every transformed query** against its saved exact count. No baseline uses a full-IMDb pretrained model. Models use all projected input rows; BayesCard limits structure learning to 200,000 rows per relationship, as in its README. Model sizes and training times are not budget matched to the sampled block estimator.

## Upstream sources and configurations

FactorJoin: https://github.com/wuziniu/FactorJoin, commit b1ba71475c5e505dc2ca80681a529a539f2eda9f. Greedy 200 bins, up to two join-key dimensions, seed 0. Use its `train_one_stats` generic/imdb-light path with a schema factory containing the actual reduced row counts. TPC-H is a schema adaptation, not an upstream published TPC-H configuration.

BayesCard: https://github.com/wuziniu/BayesCard, commit a6ca7e2c1450930ab17e40269d149e7abeb3fd52. One Bayesian network for each FK/PK relationship's outer join, upstream fanout preparation and factorized ensemble inference, Chow-Liu with one parent, root 0, 30 MCVs/60 bins, structure sample cap 200,000, seed 0, exact-jit inference. Query planning uses upstream greedy factor selection **without RDC**, with metadata freshly reconstructed from these data; it does not use the distributed full-IMDb ensemble loader or RDC pickle. SQL-unused row IDs are added for preparation and then removed by upstream join preparation. It is a retrained, adapted baseline, not a claimed reproduction of the paper's tuned configuration.

## Repairs retained transparently

No tracked upstream source was edited. Repairs reside in our wrappers.

1. FactorJoin's small-domain `equal_freq_binning` branch returns a Bucket when its caller requests `(bins, means)`. The adapter returns the same object's bins and means.
2. FactorJoin bucketization produces valid bucket 0; its BN code labels IDs <=0 as NULL. For these inputs, every join key is nonnull and nonnegative (asserted), so the repaired inference retains bucket 0. Original estimates and separate repaired estimates are both saved. In SF 0.1, the uncorrected version loses the entire single-bucket supplier group and returns ten false zeros. Repaired runs reuse the trained models; they do NOT have separate training times.
3. BayesCard's preparation and SPN-based query-planning metadata use distinct enum classes. The adapter maps type names, with no change to values.
4. BayesCard's type detector uses a distinct-count threshold of rows/20, while its discretizer uses rows/30. The adapter makes declared types agree with the actual discretizer; otherwise some date histograms are decoded as categories.
5. BayesCard's JIT probability routine returns zero on empty evidence. The adapter uses P(TRUE)=1. This prevents false suppression of nation/customer/order estimates by an empty denominator factor.
6. If a numerator predicate decodes to empty support, the adapter returns the upstream ensemble's existing cardinality floor of one. It does not call the decoder a second time on None. An unsupported denominator remains an error. Thus empty answers are generally estimated as one, not exactly recognized as empty.

Intermediate pre-repair results are retained for diagnosis, not used as the headline baselines. The upstream error traces are retained. Full-domain distribution estimates from learned BNs are not certified error bounds.

## Running

Within the supplied Linux experiment environment, install BayesCard with `bash multidataset_study/install_bayescard.sh` (requires a C/C++ compiler). It reuses the pinned CPU-only FactorJoin dependency environment. Then run `python multidataset_study/run_baselines.py`. The runner is serial, fixes PYTHONHASHSEED=0, and requires old baseline_results to be moved aside before a fresh run. Python 3.9 is used for both upstream systems; Python 3.12 handles DuckDB data preparation. Build details/versions are recorded in the accompanying files. The packaged Docker extension is an untested portability wrapper; these Python drivers were exercised in this environment.

`baseline_results/*.json` retain original SQL, encoded SQL, exact counts, predictions, timing repetitions, and exceptions. `analyze_baselines.py` reports positive-result q-error with predictions floored at one, all-query failure counts, empty-result behavior, and point-estimate relative error <=50%. This is empirical accuracy, NOT certification within 50%.

Timing is a shared-host diagnostic. The baseline timed call includes SQL parsing, factor construction, and inference. Block timing uses a different execution interface. Do not interpret these as matched-budget, equal-interface speedups. Run controlled, repeated, multi-seed larger-scale studies before making a conference-level superiority claim.
