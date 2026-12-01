# Supplemental EC2 WanderJoin 1 ms / 10 ms campaign

This supplement runs after `python3 scripts/reproduce.py setup` from the public
repository root. It needs restored data, Python environments, XDB and the
source-validated DuckDB 1.4.5 injection build. Preflight checks source hashes
and the local binary build receipt. No AWS resources are provisioned.
Ubuntu 24.04 x86_64, r7a.8xlarge, Stockholm is the existing target.
Preflight requires at least 40 GiB free on the experiment volume: fresh smoke
and full IMDb clusters retain several GiB each, plus WAL and result archives.

Eight fresh configurations: STATS-CEB (146), IMDb-JOB-light (70), Financial (106)
and SKEW (64), each at 1 ms and 10 ms per XDB estimation call. The original
100 ms experiments remain untouched. This adds 772 query/configurations and
3,088 E2E executions including warm-ups, plus separate full-query CE calls.

## Measurement contract

- Original XDB implementation and NULL-key fix, initial walk-order samples=100.
  Only WITHTIME/REPORTINTERVAL changes from 100 to 1 or 10 ms. Initial sampling,
  SQL/planning and transport overhead means wall-clock latency can exceed budget.
- Same frozen data/queries, same native injection engine and index treatment.
  PK+FK ART on real data; the original nonunique join-key ART treatment on SKEW.
- One sequential job and one DuckDB execution thread. Numerical-library thread
  settings=1. Hold the original machine-wide benchmark flock for the whole sweep.
  Avoid unrelated workloads on the instance; the lock cannot prevent them.
- Fresh XDB cluster, tables, indexes and buffer warming for every job. Stored
  state includes retained heap tables, indexes and generated sampling row IDs.
- Full-query CE: one untimed warm-up, three timed calls; retain all estimates
  and latencies, median estimate and median latency per query. Report arithmetic
  mean latency and geometric-mean q-error across queries (floored at one).
- E2E: one untimed warm-up and three timed repetitions per query; each computes
  fresh cardinalities for all connected subplans, injects them, prepares a fresh
  native DuckDB plan and executes it. Separate CE/transport, native prepare,
  execution and E2E fields are retained. Injection validation is outside timing.
- Timeout policy matches the original: 120 seconds for the harness's protected
  native prepare/execution phase. External CE is outside that native timer, so
  this is **not** a strict 120-second wall-clock deadline on the entire attempt.
  Timed-out repetitions contribute 120 seconds to both execution and total E2E
  before the query median. Other failures remain explicit and are not imputed.
  A job-level 48-hour watchdog catches hangs; it does not fabricate query results.
- XDB randomness remains as in the original campaign; three repetitions are
  required measurements, not a guarantee of multi-seed statistical robustness.

## Upload and launch

Use the instance's **current** public IPv4 address:

```bash
scp -i ~/.ssh/experiment-key.pem \
  output/server/cardinality-wanderjoin-budgets.tar.gz \
  output/server/cardinality-wanderjoin-budgets.tar.gz.sha256 \
  ubuntu@SERVER_IP:~/
ssh -i ~/.ssh/experiment-key.pem ubuntu@SERVER_IP
sha256sum -c cardinality-wanderjoin-budgets.tar.gz.sha256
cd ~/ce
tar -xzf ~/cardinality-wanderjoin-budgets.tar.gz
bash full_scale_benchmark/server_wanderjoin/run.sh preflight
bash full_scale_benchmark/server_wanderjoin/launch_tmux.sh
```

The tmux pipeline runs preflight, two queries for **each of the eight** smoke
configurations, then full measurements. Your Mac can disconnect. Smoke and full
results are in separate directories and smoke measurements are never pooled.
The shell stops on failed smoke checks rather than changing the protocol.

The default pipeline archives results and **shuts the machine down one minute
after completion**. AWS instance-initiated shutdown behavior must remain **Stop**,
as previously configured. Technical job failures leave the instance running for
inspection. Query-level estimation failures/timeouts remain reported coverage.
To run without automatic stop, use these commands inside your own tmux session:

```bash
bash full_scale_benchmark/server_wanderjoin/run.sh smoke
bash full_scale_benchmark/server_wanderjoin/run.sh run --archive
```

There is no automatic build/download step: if preflight fails, fix the missing
existing installation before measurements. Do not substitute a stock DuckDB pip
library or silently rebuild a different injection version.

## Monitor and resume

```bash
tmux attach -t wanderjoin-budgets
tail -f ~/ce/server_runs/wanderjoin_control/pipeline.log
cat ~/ce/server_runs/wanderjoin_budgets/report.md
tail -f ~/ce/server_runs/wanderjoin_budgets/stats__wanderjoin_1ms/attempt-001/worker.log
```

Detach using Ctrl-B, then D. Completed jobs are verified and skipped on rerun.
An interrupted/failed job requires `run --retry-failed --archive`; it gets a new
attempt and earlier evidence is preserved. Resume is at job boundaries. To
restore automatic stop add `--stop-after`. Never run a second experiment process
outside the shared lock. No dependency installation/model building may overlap.

## Saved results and reporting

`server_runs/wanderjoin_budgets/` contains per-job status, immutable attempts,
full-query CE samples, all E2E repetitions, injected maps/traces, physical plans,
truth verification, budget metadata, preprocessing times and measured state sizes.
`summary.json`, `summary.csv`, `report.md` update after each job; reporting can be
repeated offline using `run.sh report`. Summary JSON includes CE/q-error mean,
median/P95/P99 (and q-error GM), execution/E2E distributions and CC's median,
geometric-mean/P95 and whole-workload speed-ups, different-plan speed-ups and
plan-agreement counts against CC and TrueCard. SQL/truth identities must match.
Plan comparisons require all three timed repetitions to succeed and select the
median-execution-time repetition, as in prior reports. Variation between the
three selected plans is explicitly counted; cardinality annotations are ignored.
The bundled CC reference is the original EC2 campaign, explicitly a separate
timing cohort. It is not a fresh paired CC control. Original records are pinned
by SHA-256 and use the same timeout convention.

Before shutdown, the result archive and SHA-256 receipt are written and synced
to EBS. The archive excludes only XDB cluster heap files (which remain on EBS);
the raw measurements and all plan/timing evidence are included. Results are
never dependent on the Mac being online. EBS persists on Stop; do not terminate
the instance or delete its volume before retrieving results.

After starting the instance again, use its new address:

```bash
scp -i ~/.ssh/experiment-key.pem \
  ubuntu@SERVER_IP:~/ce/server_runs/wanderjoin_budgets-results.tar.gz .
scp -i ~/.ssh/experiment-key.pem \
  ubuntu@SERVER_IP:~/ce/server_runs/wanderjoin_budgets-receipt.json .
```

These new rows can be added to the latency/accuracy, resource, E2E and plan
comparison reports. Nothing automatically overwrites the paper's existing rows
or PDFs. A low-budget missing estimate is a coverage failure, never native CE.

## Local checks

```bash
python3 -m unittest discover -s full_scale_benchmark/server_wanderjoin -p 'test_*.py' -v
```

Pure-Python checks exercise budget forwarding, eight-job roster, median/capping
semantics and speed-up direction. Only EC2 smoke checks validate live XDB and
DuckDB execution; the full eight-job campaign has completed on EC2; clean-host rebuilding of this public release remains a separate validation step.

## Public repository entry point

Use `python3 scripts/reproduce.py wanderjoin` for the public pipeline. It runs
without shutdown and preserves separate output. The historical standalone
`launch_tmux.sh` in this directory retains its archive-and-shutdown behavior.
The historical binary hash remains provenance; fresh compilers are validated
against their own build receipt and the frozen integration sources instead.
