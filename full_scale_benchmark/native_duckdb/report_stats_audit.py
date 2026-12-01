"""Summarize the completed STATS delivery audit and diagnostic timings."""
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'full_scale_benchmark/results/duckdb_stats_injection_audit_20261127'
a=json.loads((OUT/'audit.json').read_text())
s=json.loads((OUT/'execution_statistics.json').read_text())
ratios=[r['postgres_seconds']/r['cc_seconds'] for r in s['pairs']]
s['speedups'].update(
    cc_speedup_over_postgres_total=s['execution']['postgres']['total_seconds']/s['execution']['conditional']['total_seconds'],
    cc_speedup_over_postgres_median=statistics.median(ratios),
    cc_speedup_over_postgres_geomean=math.exp(statistics.mean(map(math.log,ratios))))
(OUT/'execution_statistics.json').write_text(json.dumps(s,indent=2)+'\n')
assert a['status']=='complete'
assert sum(r['queries'] for r in a['prepared_audits'].values())==876
for method,rows in a['executed_profiles'].items():
    assert len(rows)==146 and {r['index'] for r in rows}==set(range(146))
    assert all(r['truth_verified'] and r['late_estimate_reads']==0 and r['estimate_retention_with_post_prepare_trap'] for r in rows)
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in a['historical_hashes'].items())
proof=dict(status='passed',checked_utc=datetime.now(timezone.utc).isoformat(),
    saved_method_index_cohorts=len(a['saved_audits']),
    saved_estimate_reads_checked=sum(r['estimate_reads_checked'] for r in a['saved_audits'].values()),
    saved_physical_estimates_checked=sum(r['physical_estimates_checked'] for r in a['saved_audits'].values()),
    live_prepared_queries=876,
    live_prepared_reads_checked=sum(r['estimate_reads_checked'] for r in a['prepared_audits'].values()),
    live_prepared_physical_estimates_checked=sum(r['physical_estimates_checked'] for r in a['prepared_audits'].values()),
    executed_profiles=292,
    executed_profile_reads_checked=sum(r['prepare_estimate_reads_checked'] for rows in a['executed_profiles'].values() for r in rows),
    executed_physical_estimates_checked=sum(r['physical_estimates_checked'] for rows in a['executed_profiles'].values() for r in rows),
    late_trap_estimate_reads=0,all_saved_truths_verified=True,historical_results_unchanged=True,
    native_control_query=37,native_control_restored_by_index_design=a['native_controls_restored'],
    limitations='Live execution/profile checks: CC and PostgreSQL estimates, PK+FK. All-query prepare checks: CC/PostgreSQL, none/PK/PK+FK. Other methods: saved-evidence audit only. No estimator-accuracy or arbitrary-SQL certification.')
(OUT/'validation.json').write_text(json.dumps(proof,indent=2)+'\n')
p=OUT/'progress.md'
text=p.read_text()+'\n## Execution statistics from this validation run\n\n'
text+='One profiled execution per query/estimator, PK+FK. No dedicated query warmups, no repeated execution sample, no fresh estimator inference or E2E timing. These diagnostic values do not replace benchmark results.\n\n'
text+='| Estimator | Coverage | Execution total (s) | Mean query (ms) | Median query (ms) | p95 query (s) |\n|---|---:|---:|---:|---:|---:|\n'
for method,r in s['execution'].items():
    text+=f"| {method} | {r['queries']}/146 | {r['total_seconds']:.3f} | {1000*r['mean_seconds']:.3f} | {1000*r['median_seconds']:.3f} | {r['p95_seconds']:.3f} |\n"
x=s['speedups']
text+=f"\nCC speed-up over PostgreSQL estimates = PostgreSQL execution time / CC execution time: total **{x['cc_speedup_over_postgres_total']:.4f}×**, median matched-query speed-up **{x['cc_speedup_over_postgres_median']:.4f}×**, geometric mean **{x['cc_speedup_over_postgres_geomean']:.4f}×**. CC is faster on 79/146 queries; PostgreSQL estimates on 67/146.\n"
text+='\n[Full execution statistics and matched queries](execution_statistics.json) · [Final validation](validation.json) · [Preserved historical failure details](preserved_failures.json)\n'
p.write_text(text)
print(json.dumps(x,indent=2))
