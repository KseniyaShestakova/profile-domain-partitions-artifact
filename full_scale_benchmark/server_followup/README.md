# Deferred paper Tables 4–6 experiments

The current native DuckDB campaign supplies the fresh Tables 2–3 baseline
measurements. This follow-up snapshots its authoritative results, including
120-second timeout replacements, then runs additional CE-only experiments.
It does not change the main campaign or introduce concurrent measurements.

The queue waits for the main campaign to exit after attempting all 55 jobs,
then acquires the same exclusive machine lock. An early abort leaves the queue
stopped with `predecessor_failed`, rather than starting alongside unfinished work.
Individual baseline failures remain explicit; they do not erase other results.

Tables 4–5 use all eleven manuscript partition strategies on STATS-CEB,
IMDb-JOB-light, Financial, and the fixed SKEW case. Each configuration performs
three native constructions, then two CE warmups and seven timed CE calls per
query. There are 44 configurations and 4,246 query estimates.

Table 6 uses three frequency strategies and ten paired seeds per dataset:
CC+sampling, sampling-only, and sampling-only with a byte-matched larger sample.
There are 40 seed rounds, 120 measured states and 11,580 query estimates. Each
query uses two warmups and seven timed calls. All three states remain resident
and the method order rotates. Matching uses bytes only, with at least 99.9%
fill of each seed's CC state and no overshoot. Report columns average per-seed
statistics, including averages of within-seed q-error quantiles.

Native CPU implementations and independent SQL/NumPy validation are reused.
The partition worker is a copied, explicitly adapted upstream driver. Its only
portability changes are source-root resolution, frozen byte-budget lookup and
fresh untimed full-map references in place of unavailable Mac binaries.
The ten-seed construction, calibration and inference functions are unmodified.
No previous predictions, model states or timings are used as measurements.

All new source hashes, original driver hashes, manuscript byte caps, seeds and
protocol settings are recorded. Results are a new Linux timing cohort; bitwise
matching to the original Mac measurements is not promised.

Server status: `~/ce-control/paper-followup-status.json`.
Queue log: `~/ce-control/paper-followup.log`.
Results: `~/ce/server_runs/paper_tables_4_6/`.

Raw results retain query timings, reference estimates, coverage, each native
construction stage, deployed states and hashes, plus SQL validation evidence.
`summary.json` contains Table 4–5 statistics and Table 6 seed averages.

Read-only preflight (does not run benchmark measurements):

```bash
python3 full_scale_benchmark/server_followup/campaign.py --preflight
```
