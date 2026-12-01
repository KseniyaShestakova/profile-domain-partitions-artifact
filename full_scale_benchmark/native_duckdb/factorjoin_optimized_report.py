"""Matched comparisons for the separate optimized FactorJoin rerun cohort."""
import csv
import json
from pathlib import Path
import statistics

from native_duckdb.indexed_campaign import successful,comparisons,quantile,value
from native_duckdb.run_matrix import save,sha


def report(output,parent,state):
    parent_plan=json.loads((parent/'queue.json').read_text())
    references={}
    for mode,cohort in [('none',Path(parent_plan['after_campaign'])),('pk',parent/'pk'),('pk_fk',parent/'pk_fk')]:
        for job in json.loads((cohort/'campaign.json').read_text())['jobs']:
            p=Path(job['result'])
            if p.exists():references[(mode,job['dataset'],job['method'])]=p
    rows=[]
    for job in state['jobs']:
        path=Path(job['result'])
        if not path.exists():continue
        data=json.loads(path.read_text());good=successful(data)
        times=[value(r)*1000 for r in good.values()]
        row=dict(dataset=job['dataset'],index_mode=job['index_mode'],method=job['method'],status=data['status'],
                 coverage=len(good),total=data['total_query_count'],
                 e2e_mean_ms=statistics.mean(times) if times else None,e2e_median_ms=quantile(times,.5),e2e_p95_ms=quantile(times,.95),
                 result=str(path),result_sha256=sha(path),speedup_over_reference={})
        for k,label in [('estimation_and_bridge_seconds','estimation_mean_ms'),('native_planning_seconds','native_planning_mean_ms'),('execution_seconds','execution_mean_ms')]:
            row[label]=statistics.mean(value(r,k)*1000 for r in good.values()) if good else None
        for method in ('conditional','duckdb','postgres','factorjoin','factorjoin_stats100','factorjoin_job_sampling'):
            ref=references.get((job['index_mode'],job['dataset'],method))
            if ref:
                refdata=json.loads(ref.read_text())
                row['speedup_over_reference'][method]=dict(comparisons(successful(refdata),good),
                    result=str(ref),result_sha256=sha(ref))
        noindex=next((j for j in state['jobs'] if j['dataset']==job['dataset'] and j['index_mode']=='none'),None)
        if noindex and Path(noindex['result']).exists():
            row['index_speedup']=comparisons(successful(json.loads(Path(noindex['result']).read_text())),good)
        rows.append(row)
    save(output/'comparison.json',dict(status=state['status'],rows=rows,
        protocol='Fresh online CE/transport + native DuckDB planning + execution; median of 3 repetitions per query, then across-query statistics. Setup, training, parity validation excluded. Failed/nonfinite estimates remain failures.',
        speedup_direction='reference E2E / optimized FactorJoin E2E; >1 means optimized FactorJoin faster; identical successful SQL/truth pairs only',
        preparation=state['preparation']))
    fields=['dataset','index_mode','status','coverage','total','estimation_mean_ms','native_planning_mean_ms','execution_mean_ms','e2e_mean_ms','e2e_median_ms','e2e_p95_ms']
    with (output/'comparison.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields);writer.writeheader()
        for r in rows:writer.writerow({k:r[k] for k in fields})
    lines=['# Optimized FactorJoin: separate native DuckDB E2E cohort','',
           'All old results are preserved. Three fresh repetitions; per-query medians. Failures are excluded from successful timing statistics with coverage explicit.','',
           'Speed-up = reference/optimized FactorJoin on matching successful query instances; >1 means optimized FactorJoin faster.','',
           '| Dataset | Indexes | Coverage | Mean E2E ms | Median ms | p95 ms | Median speed-up over CC | p95 speed-up over CC |',
           '|---|---|---|---:|---:|---:|---:|---:|']
    def fmt(x):return '—' if x is None else f'{x:.3f}'
    for r in rows:
        c=r['speedup_over_reference'].get('conditional',{})
        lines.append(f"| {r['dataset']} | {r['index_mode']} | {r['coverage']}/{r['total']} | {fmt(r['e2e_mean_ms'])} | {fmt(r['e2e_median_ms'])} | {fmt(r['e2e_p95_ms'])} | {fmt(c.get('median'))} | {fmt(c.get('p95'))} |")
    (output/'report.md').write_text('\n'.join(lines)+'\n')
