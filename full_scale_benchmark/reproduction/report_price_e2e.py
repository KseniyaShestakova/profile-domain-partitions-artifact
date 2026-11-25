"""Summarize original PRICE/PilotScope E2E without hiding coverage gaps."""
import argparse
import json
import math
from pathlib import Path
import statistics

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('artifact', type=Path)
args = p.parse_args()
audit_path = args.artifact / 'count_audit.json'
audit = json.loads(audit_path.read_text()) if audit_path.exists() else {'datasets': {}}
report = {
    'pipeline': 'Original PRICE published checkpoint/features with PilotScope PostgreSQL cardinality injection',
    'scope': 'Native PostgreSQL executor time. Original PRICE convention: offline predictions; exact single-table cardinalities. Not comparable directly to the shared DuckDB optimizer track.',
    'datasets': {},
    'timeout_policy': 'Unfinished executions at the 300-second limit are right-censored (>300 seconds). Use exactly 300 seconds for each such query in means, medians and all quantiles; do not retry. Quantile table cells selecting a censored observation display "> 5min".',
    'quantile_method': 'Empirical nearest-rank: sorted per-query times, rank ceil(p*N), with p50 used for the median. Completed queries use the mean of their repetitions.',
}
for name in ['imdb', 'stats']:
    path = args.artifact / name / 'result.json'
    if not path.exists():
        continue
    d = json.loads(path.read_text())
    audited = {r['index']: r for r in audit['datasets'].get(name, {}).get('count_discrepancies', [])}
    selected, anomalies, unresolved = [], [], []
    for row in d['rows']:
        source = 'main run'
        executions = row['executions'] if row.get('status') == 'ok' else []
        a = audited.get(row['index'], {})
        rerun = a.get('snapshot_validated_reexecutions', [])
        if not executions and a.get('injection_preserves_result') and len(rerun) == d['repeats'] and all(e['status'] == 'ok' for e in rerun):
            executions, source = rerun, 'independent snapshot audit and reexecution'
        if not executions:
            unresolved.append(row['index'])
            continue
        accepted = []
        for e in executions:
            # The executor interval fits inside the enclosing client interval.
            # Keep raw values but flag material disagreement between clocks.
            if e['execution_seconds'] > e['wall_seconds'] + max(.05, .02 * e['wall_seconds']):
                anomalies.append(dict(index=row['index'], repeat=e['repeat'], execution_seconds=e['execution_seconds'], wall_seconds=e['wall_seconds'], source=source))
            else:
                accepted.append(e['execution_seconds'])
        selected.append(dict(index=row['index'], source=source, repetitions=len(executions), accepted_timing_repetitions=len(accepted),
                             mean_executor_seconds=statistics.mean(accepted) if accepted else None,
                             raw_mean_executor_seconds=statistics.mean(e['execution_seconds'] for e in executions),
                             mean_client_wall_seconds=statistics.mean(e['wall_seconds'] for e in executions)))
    means = [r['mean_executor_seconds'] for r in selected if r['mean_executor_seconds'] is not None]
    wall = [r['mean_client_wall_seconds'] for r in selected]
    timeouts = [r for r in d['rows'] if any(e['status'] == 'timeout' for e in r['executions'])]
    values = [dict(index=r['index'], seconds=r['mean_executor_seconds'], censored=False) for r in selected if r['mean_executor_seconds'] is not None]
    values += [dict(index=r['index'], seconds=300., censored=True, actual_seconds='>300', note='Execution exceeded300seconds; no retry requested') for r in timeouts]
    ordered = sorted(values, key=lambda r: (r['seconds'], r['index']))
    quantiles = {}
    for percentile in (50, 90, 95, 99, 100):
        if ordered:
            chosen = ordered[max(0, math.ceil(percentile / 100 * len(ordered)) - 1)]
            quantiles[str(percentile)] = dict(seconds=chosen['seconds'], query_index=chosen['index'], censored=chosen['censored'],
                                              display='> 5min' if chosen['censored'] else f"{chosen['seconds']:.3f}s")
    capped = [r['seconds'] for r in values]
    capped_raw = [r['raw_mean_executor_seconds'] for r in selected] + [300.] * len(timeouts)
    capped_wall = wall + [300.] * len(timeouts)
    checkpoint = json.loads((Path(d['checkpoint_manifest']).parent / (name + '.json')).read_text())
    report['datasets'][name] = dict(
        result_path=str(path.resolve()), main_run_status=d['status'],
        status=('complete_with_audited_snapshot_differences' if audited else 'complete') if len(selected) == len(d['rows']) and d['status'].startswith('complete') else d['status'], queries=len(d['rows']),
        complete_queries=len(selected), common_truth_verified_queries=sum(r.get('status') == 'ok' for r in d['rows']),
        aggregation_query_count=len(values), censored_queries=len(timeouts),
        timeout_indices=[r['index'] for r in d['rows'] if any(e['status'] == 'timeout' for e in r['executions'])],
        error_indices=[r['index'] for r in d['rows'] if r['index'] in unresolved and not any(e['status'] == 'timeout' for e in r['executions'])],
        timeout_seconds=d['timeout_seconds'], repetitions=d['repeats'],
        mean_executor_seconds=statistics.mean(capped) if capped else None,
        median_executor_seconds=quantiles.get('50', {}).get('seconds'), quantiles=quantiles,
        per_query_summary_values=sorted(values, key=lambda r: r['index']),
        successful_workload_executor_seconds=sum(means),
        capped_workload_executor_seconds=sum(capped),
        mean_client_wall_seconds=statistics.mean(capped_wall) if capped_wall else None,
        raw_mean_executor_seconds=statistics.mean(capped_raw) if capped_raw else None,
        timing_anomalies=anomalies, timing_aggregation='Per-query mean of repetitions, then across queries. Raw executor intervals exceeding enclosing client interval by >max(50ms,2%) are retained but excluded from the quality-filtered mean.',
        per_query_means=selected,
        count_audit=audit['datasets'].get(name),
        native_vs_common_truth_indices=list(audited),
        offline_checkpoint_summary=checkpoint['summary'],
        database=d['database'],
        corrected_published_subplans=[dict(index=r['index'], correction=s['published_subplan_correction'])
                                     for r in d['rows'] for s in r.get('injected_subqueries', []) if s.get('published_subplan_correction')],
        truth_snapshot_mismatch_indices=[r['index'] for r in d['rows'] if r['published_truth'] != r['common_truth']],
    )
(args.artifact / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
lines = [report['pipeline'], '', report['scope'], '',
         'All times below are seconds. Query timings average three repetitions when complete.',
         report['timeout_policy'], report['quantile_method'],
         'IMDb spans the saved November 10 run and November 11 continuation. The count audit adds separately verified repetitions.',
         'Material executor/client clock disagreements are flagged; raw and quality-filtered means are both saved.', '']
for name, d in report['datasets'].items():
    lines += [name + ': ' + str(d['complete_queries']) + '/' + str(d['queries']) + ' complete',
              '  timeout seconds: ' + str(d['timeout_seconds']),
              '  mean executor seconds: ' + str(d['mean_executor_seconds']),
              '  median executor seconds: ' + str(d['median_executor_seconds']),
              '  percentile table values: ' + str({('p' + p): v['display'] for p, v in d['quantiles'].items()}),
              '  queries included in summary: ' + str(d['aggregation_query_count']),
              '  raw mean executor seconds: ' + str(d['raw_mean_executor_seconds']),
              '  common-truth verified queries: ' + str(d['common_truth_verified_queries']),
              '  timing clock anomalies: ' + str(len(d['timing_anomalies'])),
              '  successful workload executor seconds: ' + str(d['successful_workload_executor_seconds']),
              '  timeout indices (zero based): ' + str(d['timeout_indices']),
              '  error indices (zero based): ' + str(d['error_indices']), '']
(args.artifact / 'report.txt').write_text('\n'.join(lines) + '\n')
table = ['Dataset | Completed | >300s | Mean (s; 300s substitution) | p50 | p95 | p99 | p100',
         '--- | --- | --- | --- | --- | --- | --- | ---']
for name, d in report['datasets'].items():
    table.append(' | '.join([name, f"{d['complete_queries']}/{d['queries']}", str(d['censored_queries']), f"{d['mean_executor_seconds']:.3f}",
                             *[d['quantiles'][p]['display'] for p in ('50', '95', '99', '100')]]))
(args.artifact / 'latency_table.txt').write_text('\n'.join(table) + '\n')
print('\n'.join(lines))
