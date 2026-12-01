# SKEW-2

Three tables r, s, t, each with 61,095 rows and columns k, cohort, active.
The 2,048 keys have the same frequency multiset in every table, but each
table assigns that multiset to keys with an independent random permutation.
Base degrees are 24 + floor(256/(rank+1)^0.6). There are no missing keys.

Hidden key cohorts (eight balanced groups) are shared across tables. A row
uses its key's cohort with probability rho, otherwise a uniform random cohort.
The independent active attribute is Bernoulli(beta). All queries filter active=1.
Separate RNG streams keep degree assignments/noise fixed across rho/beta;
active sets at beta=0.25 are subsets of those at beta=0.5.

There are 24 configurations: seeds 17/29/43, rho 0/0.5/0.95/1, beta 0.5/0.25.
Each contains three full tables (183,285 rows); all configurations total
72 CSVs and 4,398,840 rows. Run each configuration in a separate empty database.

There are 64 distinct COUNT equijoin queries, reused in each configuration:
16 aligned equalities, 16 different-cohort equalities, 16 aligned ranges,
and 16 different ranges. Each family has eight two-table and eight three-table
queries. This gives 1,536 query instances. Different ranges all have width three;
start triples are (0,1,2), (1,2,3), (2,3,4), (3,4,5), (2,1,0), (3,2,1),
(0,3,5), (5,2,0). Two-table queries use the first two starts. The first six
patterns have partial overlap and the last two have no common cohort at rho=1.
Aligned ranges retain the SKEW-1 width-two convention (width one at the endpoint).
All bounds are within 0..8; there is no out-of-domain clipping in the new family.

variants/<configuration>/ has r.csv, s.csv, t.csv, truth.csv and load.sql.
queries.sql and workload.json specify all 64 statements. query_instances.csv
contains all SQL/truth pairs. manifest.json records data hashes, realized
selectivities, frequency diagnostics, and zero-answer counts. All 1,536 truths
were checked independently by exact SQL joins of grouped key counts.

From this package root, load a fresh DuckDB database, for example:

    duckdb skew2.duckdb < variants/seed17_rho0.95_beta0.5/load.sql

Regenerate to a fresh path with:

    python generate.py --output /tmp/SKEW-2-rebuilt

Generation needs NumPy and DuckDB (versions in requirements.txt). The auxiliary
unique-key dictionary used by some learned baseline adapters is not a fourth
logical dataset table. No estimator output is used to generate data or queries.
