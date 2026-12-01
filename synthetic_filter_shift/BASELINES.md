# Baselines on the frozen synthetic filter-shift workload

`baselines.py` runs fresh, isolated model construction/inference on the same data
and 576 target SQL/truth pairs as `results_20261124/results.json`. Every worker
regenerates data and verifies its table hashes and target SQL before building.
No baseline receives query answers or evaluation predicates during training.
TKHist receives filter *column names*, as in its existing schema transfer.

This is an accuracy stress test. Baselines retain their existing configurations;
their storage, preprocessing effort, and online effort are **not matched** to
ours. Native Block/CC predictions come from the frozen preceding run. Model
metrics retain preprocessing/storage information, but the comparison makes no
latency, optimizer execution, or resource-efficiency claims. Q-error measures the
reported cardinality, including FactorJoin/LpBound upper-bound predictions; this
is not a certificate-validity experiment.

Data generation and Python model seeds are fixed. XDB exposes no RNG seed in
this driver, and SumRDF's upstream MinHash builder is unseeded; their exact
predictions need not repeat bit-for-bit. XDB's three individual calls are saved.

| Baseline | Implementation/configuration |
|---|---|
| DuckDB | Fresh physical tables, ANALYZE and native EXPLAIN estimates |
| FactorJoin | Existing original-source transfer; upstream greedy 200-bin model and original inference |
| BayesCard | Existing original-source transfer; original BN ensemble on schema relationship samples |
| DeepDB | Existing original-source transfer; public README relationship ensembles, 1m sample cap, original interpreted inference |
| TKHist | Existing pinned original histogram operators; 200 grid edges, top-k 10, 4,000 dominant keys/path |
| LpBound | Original statistics/LP frontend, 5,000 MCVs, 128 buckets, pmax 10; existing lossless numeric rank transport, no FK-PK declarations |
| SumRDF | Original Java implementation and existing bag-preserving tuple-to-RDF encoding; equality filters only |
| PRICE | Four unchanged original statistics generators, original SQL features/padding and published pretrained checkpoint; fixed schema column types; online PostgreSQL EXPLAIN |
| Wander Join | Original XDB implementation and documented existing NULL-walk fix; 100 ms sampling budget, 100 initial samples; median of three independent calls |
| FLAT | Unavailable: public FSPN artifact lacks the relational ensemble/SQL pipeline; no substitute estimates |

## Lossless dictionary bridge

The original FactorJoin/BayesCard/DeepDB transport requires a unique key role.
The synthetic fact tables each contain repeated keys. For these three methods,
the runner supplies an additional dictionary table containing every key exactly
once, and declares each fact key as referencing it. Their existing transport
adds that dictionary as a bridge to the query. This preserves every original
answer because each key has one dictionary match. It does not assert uniqueness
on repeated fact keys, insert an arbitrary parent fact table, or replace truth.
Models receive the dictionary during training, and retain its inference state.

Each successful learned-method result includes both target SQL and transported
SQL. `validate_baselines.py` independently executes the **actual transported
SQL**, pushing local grouped counts below the join to avoid materializing large
answers, and checks it against the original query truth. Source exports and
transport metadata remain with each model. Existing upstream compatibility
changes are those documented by `reproduction/original_transfer.py`; this runner
does not change the algorithms.

## Failures, retries and reporting

The coordinator serializes jobs under the common machine lock, uses separate
processes/environments, and checkpoints each query. Every attempt gets a fresh
directory; failed attempts are preserved. Existing complete jobs are reused.
Unsupported predicates are never dropped. Native Block/CC quantiles in each
baseline row use precisely that baseline's successful query subset.

PRICE's original feature builder can reject a range starting at the maximum
observed value when its histogram computes zero interval selectivity. The
`cohort >= 7 AND cohort < 8` queries are such a case despite having positive
truth; these failures remain explicit, without an upstream algorithm repair.
SumRDF range predicates remain unsupported. Exact-zero joins are separated by
their recorded zero counts; q-error uses `max(cardinality,1)` and can be very
large when a method predicts a positive cardinality for an empty join.

## Reproduce and validate

Run from the repository root. The baseline driver defaults to the frozen native
reference and `synthetic_filter_shift/baselines_20261124`. Change `--output` for
an independent run. PRICE owns fresh temporary PostgreSQL clusters under its
output directories; original XDB uses the existing stopped isolated XDB cluster.
Both require permission to create local sockets/shared memory when sandboxed.

```sh
PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
MPLCONFIGDIR=/tmp/cardest-mpl-cache XDG_CACHE_HOME=/tmp/cardest-cache \
  multidataset_study/bc-env/bin/python \
  full_scale_benchmark/reproduction/benchmark_exclusive.py \
  multidataset_study/bc-env/bin/python synthetic_filter_shift/baselines.py

PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python \
  synthetic_filter_shift/validate_baselines.py

PYTHONPYCACHEPREFIX=/tmp/cardest_pycache \
  multidataset_study/bc-env/bin/python synthetic_filter_shift/plot_baselines.py
```

Use `--methods` and/or `--cases` for a subset. Case IDs index the frozen native
reference's `runs` array. The initial pilot used case 2 (seed 17, dependence
0.95); its sandbox-denied PRICE/XDB attempts are preserved alongside subsequent
successful attempts. The full run covers all 12 seed/dependence cases.

Outputs are [the report](baselines_20261124/report.md), detailed
[comparison rows](baselines_20261124/comparison.csv),
[query/model records](baselines_20261124/comparison.json), job logs, model state
and `validation.json`. All outputs remain separate from manuscript evidence.
