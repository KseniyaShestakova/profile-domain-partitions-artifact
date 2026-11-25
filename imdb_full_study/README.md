# Full IMDb / JOB-light partition comparison

## Reproduction and scope

```sh
PYTHONPYCACHEPREFIX=/tmp/cardest_pycache multidataset_study/bc-env/bin/python imdb_full_study/prepare.py
PYTHONPYCACHEPREFIX=/tmp/cardest_pycache multidataset_study/bc-env/bin/python imdb_full_study/run.py
```

Run preparation only on a fresh directory: it refuses to overwrite an existing
database. Reuse the prepared database for subsequent experiment runs.

Source: `https://event.cwi.nl/da/job/imdb.tgz`, 1,263,193,115 bytes. Verified SHA256:
`25f9d893c54f903366e0c263f88db0d429dbc2b159d4987ebc1e203242a7e988`.
This is the same canonical historical snapshot used for the preceding 1% pilot.
The archive is retained locally. Ingestion reads the six JOB-light tables in
250,000-row chunks and retains ALL rows, projecting only the numeric columns
used in the existing JOB-light experiment. Other IMDb tables and string columns
not used by this workload are not loaded. This is full-row JOB-light, not full JOB.

The workload is the unchanged 70 SQL queries in
`multidataset_study/job_light_queries.sql`. The local copy is `workload.json`;
`queries.json` adds newly computed full-data answers. No answers from the 1%
subdatabase are reused. No queries, parameters or partitions are selected by
their observed accuracy.

## Scalable implementation

The six algorithms are unchanged in design: frequency; original profile/SVD
spectral; 32-component SVD; degrees appended after SVD; K/4 heavy singletons;
degrees plus heavy singletons. The latter singleton blocks consume the same
total budget. K is 32 or 64. Settings and weights match the preceding pilots.

For memory use, profile arrays and degree features are allocated once as float32,
rather than constructing a list of dense int64 histograms and copying it to a
float64 matrix. Each input histogram count is checked to be below 2^24, so these
integer counts are exactly representable. The new profile builder was checked
against the existing builder on the 1% IMDb data: all degree and histogram counts
match exactly. SVD/clustering now operates on float32 and may produce different
partitions from float64; this is explicitly an implementation adaptation, not a
bitwise reproduction of prior spectral labels. Keys and sample values remain
float64; block labels are int32; estimation arithmetic is float64.

All source tables are released before embedding/clustering. Exact filtered
per-key count vectors are cached only to compute truths and full-data diagnostic
estimates efficiently. These oracle vectors are not used in fitting, candidate
selection or sampled inference, and are not part of the deployed synopsis.

## Fair comparison and measurement

Six uniform sample seeds: 17/29/43/59/71/89. Each retains 8,192 rows per table,
49,152 rows total, with inverse inclusion weights. Identical row indices and
weights are used for all algorithms. Persistent payload includes retained source
columns, block labels, weights, every domain key, the key-to-block assignments and
block sizes; equality is asserted across methods for every K/seed. Temporary
profiles, embeddings, full-data oracle vectors, Python objects and allocator
overhead are excluded. Peak process memory is not measured.

With millions of distinct movie IDs, maps may dominate persistent memory even
though samples are small. The measured footprint should not be interpreted as
an implementation with a compressed or implicit mapping.

Partition construction includes its necessary source statistics, quantiles, SVD
and clustering. Frequency is charged only key/degree collection and sorting.
Loading, one-time CSV ingestion, download and truth generation are separate.
Sampling and block assignment are reported separately. These are single-run,
single-numerical-thread component timings on the local machine, not repeated
isolated wall-clock performance trials. Shared stages are charged to each method
when reporting standalone build cost.

## Validation

Every full-data truth is computed from exact filtered key frequencies and checked
against an independent DuckDB grouped join. Three representative queries are
also checked with raw COUNT(*) SQL. The full-data diagnostic estimator aggregates
those exact key counts into each candidate partition. Sampled estimates use the
same row-filtering/block-count estimator as previous experiments and are checked
with an independent DuckDB grouped query for three queries per method/K on seed17.
Q-error floors truth and estimate at one; false-zero counts are reported explicitly.
Sample seeds and workload queries are correlated; no significance claims.

`results.json` stores all predictions and times, `summary.json` also has per-seed
metrics, and `report.txt` gives pooled sampled and full-data comparisons. Label
arrays and `keys.npy` preserve fitted partitions. The source manifest contains
row counts and ingestion timing. No C++ estimator or default was changed.

## Results

The full source has 62,121,470 rows and 2,528,312 movie keys. All 70 answers are
positive, from 9 to 9,537,310,863 rows. Import of the projected tables took
14.622 seconds after the archive download; subsequent loading took 0.697 seconds.
The source database and archive together occupy approximately 1.4 GiB on disk.

At K=64 (median / p95 q-error; lower is better):

| Method | 8,192 rows/table | 32,768 rows/table | Full-data counts | Partition seconds |
|---|---:|---:|---:|---:|
| Frequency | 1.5821 / 1224.0000 | 1.5728 / 72.0000 | 1.4326 / 12.7301 | 23.065 |
| Original spectral | 1.3167 / 1224.0000 | 1.2349 / 72.0000 | 1.1544 / 4.4558 | 30.572 |
| Spectral, 32 components | 1.2639 / 1224.0000 | 1.2428 / 72.0000 | 1.1483 / 3.2073 | 34.194 |
| Spectral + degrees | 1.3175 / 1224.0000 | 1.1947 / 195.4026 | 1.1033 / 1.9939 | 30.494 |
| Spectral + heavy singletons | 1.3101 / 1224.0000 | 1.2906 / 72.0000 | 1.2059 / 4.9701 | 30.628 |
| Spectral + degrees + heavy | 1.3288 / 1224.0000 | 1.1772 / 72.2701 | 1.1066 / 2.2287 | 30.367 |

The second sample budget was added after the first run showed widespread false
zeros. It reuses exactly the same fitted maps; no objective or partition is
retuned. Run `larger_samples.py` to reproduce this sensitivity experiment.
Both experiments match rows, weights and storage across methods within each
budget. At K=64 persistent payload is 31,847,584 bytes (30.372 MiB) for 8,192
rows/table, and 36,369,568 bytes (34.685 MiB) for 32,768 rows/table. Larger samples
increase total payload by about 14.2% because the explicit key map dominates.
Sampling plus block assignment takes roughly 0.05–0.06 seconds at the smaller
budget and 0.20–0.22 seconds at the larger one. Full-data counts are diagnostic
oracle input, NOT a synopsis at either of these memory budgets.

At K=32, full-data frequency median/p95 is 1.6410/18.4285, original spectral
1.2952/10.2061 and degree-preserved spectral 1.1159/2.3438. With 32,768 samples,
frequency is 1.7875/72.0000, spectral 1.4160/136.0442, degree-preserved
1.1984/72.0000 and combined 1.1955/72.0130. See both report files for all variants.

### Sampling failure diagnosis

Every configuration has 420 query/seed cases (70 queries times six seeds).
At 8,192 rows/table there are 54 cases where at least one local predicate has
no matching sampled row. At 32,768 there are still 32 such cases. These misses
force zero estimates regardless of partition quality. This is independently
verified by `audit_samples.py` and recorded in `sample_audit.json`.

At K=64 the smaller sample produces 55–58 total false zeros by method. The larger
sample produces 32 for frequency/original spectral/rank32/heavy, 34 for degrees,
and 33 for degrees+heavy. Extra zeros arise even when local factors are nonzero,
because their retained block supports do not overlap. This explains why better
full-data partitions do not guarantee better sampled tail accuracy. Missing
local-filter hits explain most, but not every, false zero.

These full-data estimates show a substantial approximation-quality gain from
degree preservation. The sampled runs do NOT establish a uniformly more accurate
method: at K=64 degree-preserved spectral has better median but worse p95 than
frequency at the larger budget. All sampled p95 values remain poor. A practical
next experiment should address sampling of rare filters/join support, with
matched memory, before claiming reliable full-JOB-light accuracy.

### Completed checks

All 10,920 predictions across the two sampled budgets and full-data diagnostics
completed. All 70 independent grouped-SQL truth checks and three raw SQL truth
checks passed. Nine additional full-source SQL block-estimate checks passed for
frequency/original spectral/degree-preserved at K=64 (`validate_full.py`, output
`full_sql_validation.json`). There are 36 independent sampled SQL checks per
sample budget, and all storage-equality assertions passed. The incremental
profile builder reproduces the original builder's exact counts on IMDb 1%.

No test-query filtering or suppression of zero estimates was used in reporting.
The workload is unchanged; this is not the full JOB query suite or evidence
about arbitrary join graphs. Original and adjusted spectral partitions share the
float32 adaptation, while frequency uses exactly representable integer counts.
