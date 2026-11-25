# Profile-aware serial V-optimal, conditional-count comparison

This is our adaptation of serial V-optimal, not an implementation claimed by the original histogram papers. The historical (F,F) baseline sorts pooled role frequencies and minimizes scalar frequency SSE. Four new variants minimize vector SSE, without test-query feedback:

- degrees / frequency: normalized log and raw per-role degrees; pooled frequency ordering.
- degrees / PC1: same vector, centered first-principal-component ordering.
- profiles / frequency: add Hellinger-transformed attribute profiles; pooled frequency ordering.
- profiles / PC1: same full vector, centered first-principal-component ordering.

For each key x and role r, L(x,r)=log(1+D(x,r))/max(1,RMS(log(1+D(:,r)))); A(x,r)=D(x,r)/max(1,RMS(D(:,r))). For concatenated profile counts P, H(x,j)=sqrt(P(x,j)/max(1,sum_j P(x,j))). Features are [L,A] or [H,L,A]. This matches the spectral baseline's input normalization. Spectral clusters rank-16 uncentered SVD features of [H,L] augmented with A; vector V-optimal retains all input dimensions in its objective. PCA is used only to order keys, not as the loss space. Equal-frequency and equal-PC1 ties use the original key order; the PC1 sign is canonicalized using the largest-magnitude loading.

Objective: sum over blocks of sum over keys of squared Euclidean distance to the block centroid. Keys have equal objective weight (degrees are features). Buckets are contiguous in the selected statistical ordering, not in numerical key order. Full global multidimensional clustering optimality is not claimed.

For domains with at most 512 keys, all boundaries are allowed. Larger domains have 512 microbins: 255 uniform-rank cuts plus 256 largest remaining adjacent squared-feature gaps (earlier rank breaks gap ties). All keys contribute to exact vector sums and squared norms. Quadratic dynamic programming searches every transition over these candidate cuts, avoiding the invalid multivariate Monge shortcut. Thus optimality is conditional on the ordering and candidate boundaries. The cut budget is fixed before measurement.

Same experiment policy as CONDITIONAL_PARTITION_COMPARISON.md: seven datasets, six partitioners, at most 64 blocks/domain, seed 17, budgeted conditional counts and 8192 block-stratified fallback rows/table. Same earlier block-only byte caps per dataset; partition-specific sample rows and summary coverage may differ. Three builds; two CE warmups and seven timed calls/query. Build statistics exclude serialization and a separately timed full-map audit dump. Measure partition build, partition fit, conditional-count build, total synopsis build, deployed serialized bytes, mean/median/P95 CE latency, mean/median/P95/P99 q-error, false zeros and supported-atom coverage. Q-error uses a floor of one. Percentiles use NumPy linear interpolation.

Every deployed count group/marginal/total is checked against SQL over source data, every native estimate and covered-atom count against independent hybrid NumPy inference. Full key maps captured before conditional-count map compaction validate retained assignments and domain block sizes; the audit dump is not deployed and not counted as synopsis bytes. Sources, workload, binaries and outputs are hashed in each record. The historical binaries and raw reports remain untouched.

Reference: Poosala et al. (1996), https://www.cs.cmu.edu/~natassa/courses/15-721/papers/p294-poosala.pdf. These vector losses and PCA/candidate-cut adaptations are ours. Single-seed results do not measure sampling robustness; V-optimal minimizes feature SSE rather than workload q-error.
