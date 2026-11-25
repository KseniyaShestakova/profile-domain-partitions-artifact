"""Coverage-aware five-metric report. Failed/time-limited runs are never zeroes."""
import argparse
import json
import os
from pathlib import Path
import numpy as np
from common import DATASETS,METHODS,QUERY_COUNTS
p=argparse.ArgumentParser();p.add_argument('outputs',nargs='+');p.add_argument('--destination',required=True)
a=p.parse_args();records={}
for root in a.outputs:
    for path in Path(root).glob('*/*/result.json'):
        d=json.loads(path.read_text());d['result_path']=str(path.resolve());records[d['dataset'],d['method']]=d
    jobs=Path(root)/'jobs.json'
    if jobs.exists():
        for job in json.loads(jobs.read_text()):
            if (job['dataset'],job['method']) in records:
                records[job['dataset'],job['method']]['job_exit_status']=job['status']
lines=['# Multi-baseline experiment report','',
       'These are fresh local integration experiments, not a completed VLDB evaluation. '
       'Integration runs overlapped other setup/validation jobs: latency ratios are provisional and need isolated reruns. '
       'All estimators use the same encoded tables, query semantics and saved truths. '
       'Our preprocessing and estimates run in C++. External models use the adapters/configurations recorded in their JSON.', '',
       'Timing: median of repeated online calls including query-specific parsing/preparation. '
       'Preprocessing includes model construction; shared database ingestion is excluded. '
       'For ours, the first native construction is reported from the stage log, not the later warmed repetition. '
       'Storage is serialized inference-state size, **not a claim of equal resident memory**. '
       'Process RSS deltas and native cache bytes are available separately where measurable. '
       'Native DuckDB statistics memory is not isolated by the current API.', '',
       'End-to-end uses a common left-deep dynamic-programming search, minimizing cumulative '
       'estimated intermediate cardinalities. Explicitly unsupported candidate subsets are skipped '
       '(recorded, with no substitute estimate), so available search spaces can differ by capability. '
       'This is followed by DuckDB execution with join reordering '
       'and build/probe swapping disabled. Total includes estimator calls and search. '
       'This tests join-order choice, not integration into a production optimizer cost model. '
       'Each successful execution is checked against the saved true count. '
       'Timeouts/errors are not replaced with artificial execution times. These measurements '
       'do not establish a native PostgreSQL/DuckDB optimizer improvement. '
       'Learned-model reload runs recompute and verify predictions; their preprocessing/storage '
       'metrics are attributed to the original training run via preprocessing_source_result. '
       'The corrected DeepDB run clears cross-query expectation caches, fixes the per-query '
       'variant seed and disables the optional incoming-multiplier refinement for pairwise models; '
       'its changed predictions are recorded, not asserted equal to the previous policy. '
       'The full-IMDb FactorJoin retry uses an exact bounded-domain membership optimization. '
       'LpBound singleton optimizer subqueries use stored table row count as a conservative bound '
       '(with available exact empty-domain checks), because its upstream join LP is unbounded for singletons. '
       'Unused join bindings are removed from subqueries to preserve NULL semantics.', '',
       'Q-error floors estimate and truth at one. Reported method-wide q-errors may cover different '
       'query subsets: use the matched-query columns for comparisons. Per-run configurations and seeds are retained in JSON; model budgets are not matched. Default pairwise training budgets are '
       '100,000 rows per relationship; actual values are in each JSON. Wander Join is a reference reimplementation '
       '(default 1,000 walks), not the optimized XDB system. LpBound uses the upstream Python frontend '
       'and native GLOP solver, not the paper’s accelerated C++ frontend. '
       'Workload-aware profiles use the even-index filter split; all-query accuracy includes that training half, so this is not a held-out evaluation. '
       'DuckDB full preprocessing is unavailable: its raw timing covers an ANALYZE call only and excludes automatic load-time statistics.', '']
def fmt(v,digits=3):return '—' if v is None else f'{v:.{digits}f}'
def e2e(row):
    runs=row.get('end_to_end',[])
    if not runs or any(r['status']!='ok' for r in runs):return None
    return float(np.median([r['total_seconds'] for r in runs]))
for dataset in DATASETS:
    lines += ['## '+dataset,'',
              '| Method | CE coverage | CE ms | Prep s | Serialized state MiB | Median / P95 q-error | E2E coverage | Sum E2E s | Status |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---|']
    for method in METHODS:
        d=records.get((dataset,method))
        if not d:
            lines.append(f'| {method} | — | — | — | — | — | — | — | not run |');continue
        label=f"[{method}]({os.path.relpath(d['result_path'],Path(a.destination).resolve().parent)})"
        s=d['summary'];total=d.get('total_query_count',d['configuration'].get('limit') or QUERY_COUNTS[dataset]);metrics=d['metrics'];times=[e2e(r) for r in d['rows']];times=[t for t in times if t is not None]
        preparation=metrics.get('preprocessing_seconds')
        if method=='ours' and metrics.get('preprocessing_stages'):preparation=metrics['preprocessing_stages'][0]['total']
        if method=='duckdb':preparation=None # ANALYZE alone is not total statistics construction
        size=metrics.get('serialized_state_bytes');size=size/2**20 if size is not None else None
        status=d['status']
        if status=='complete' and any(e.get('status')!='ok' for r in d['rows'] for e in r.get('end_to_end',[])):status='partial_execution_failures'
        if d.get('job_exit_status')=='timeout':status='job timeout ('+d.get('stage','see log')+')'
        if method=='flat' and status=='setup_failed':status='implementation unavailable'
        lines.append(f"| {label} | {s['succeeded']}/{total} | {fmt(s['median_estimation_ms'])} | {fmt(preparation)} | {fmt(size)} | {fmt(s['median_qerror'])} / {fmt(s['p95_qerror'])} | {len(times)}/{total} | {fmt(sum(times) if times else None)} | {status} |")
    ours=records.get((dataset,'ours'))
    if ours:
        byid={r['index']:r for r in ours['rows']}
        lines += ['', '| Comparator | Matched CE queries | Ours / comparator median q-error | Matched E2E queries | Comparator / ours total-time ratio |','|---|---:|---:|---:|---:|']
        for method in METHODS:
            if method=='ours' or (dataset,method) not in records:continue
            pairs=[(byid[r['index']],r) for r in records[dataset,method]['rows'] if r['index'] in byid and r.get('estimate') is not None and byid[r['index']].get('estimate') is not None]
            if not pairs:continue
            qp=[float(np.median([pair[i]['qerror'] for pair in pairs])) for i in (0,1)]
            ep=[(e2e(x),e2e(y)) for x,y in pairs if e2e(x) is not None and e2e(y) is not None]
            ratio=sum(y for x,y in ep)/sum(x for x,y in ep) if ep else None
            lines.append(f'| {method} | {len(pairs)} | {qp[0]:.3f} / {qp[1]:.3f} | {len(ep)} | {fmt(ratio)} |')
    lines += ['', '| Method | Held-out CE coverage (odd indices) | Held-out median / P95 q-error |', '|---|---:|---:|']
    for method in METHODS:
        d=records.get((dataset,method))
        if not d:continue
        rows=[r for r in d['rows'] if r['index']%2==1 and r.get('estimate') is not None]
        total=d.get('total_query_count',d['configuration'].get('limit') or QUERY_COUNTS[dataset])//2
        errors=[r['qerror'] for r in rows]
        med=float(np.median(errors)) if errors else None
        high=float(np.quantile(errors,.95)) if errors else None
        lines.append(f'| {method} | {len(rows)}/{total} | {fmt(med)} / {fmt(high)} |')
    lines += ['']
lines += ['## Failures and exclusions','']
for (dataset,method),d in records.items():
    errors=[]
    if d.get('error'):errors.append(d['error'].strip().splitlines()[-1])
    for row in d['rows']:
        if row.get('error'):errors.append(row['error'].strip().splitlines()[-1])
        for e in row.get('end_to_end',[]):
            if e.get('error'):errors.append(e['error'].strip().splitlines()[-1])
    if errors:lines.append(f'- {dataset}/{method}: '+ '; '.join(sorted(set(errors))) )
lines += ['', 'Raw per-query estimates, truths, repeated timings, selected join orders, query SQL, '
          'exceptions and artifact paths are retained in the result JSON files. '
          'Setup logs and partial results are preserved; missing values must not be treated as zero.']
out=Path(a.destination);out.parent.mkdir(parents=True,exist_ok=True);out.write_text('\n'.join(lines)+'\n')
print(out)
