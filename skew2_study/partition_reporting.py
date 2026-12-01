"""Audit and aggregate the SKEW Table 4 partition campaign."""
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics

from partition_comparison import ROOT,STRATEGIES,DATA,sha,read,save


def quantile(values,p):
    values=sorted(values);x=(len(values)-1)*p;lo=math.floor(x);hi=math.ceil(x)
    return values[lo]+(values[hi]-values[lo])*(x-lo)


def report(output):
    output=Path(output);manifest=read(DATA/'manifest.json');rows=[];checks=[]
    baseline=read(ROOT/'full_scale_benchmark/results/historical_partitions_conditional_20261124/stats/degree_preserved/result.json')['environment']
    for strategy in STRATEGIES:
        path=output/strategy/'result.json';record=read(path)
        assert record['status']=='complete' and len(record['rows'])==64
        assert record['manifest_sha256']==sha(DATA/'manifest.json')
        assert record['native_library_sha256']==baseline['native_library_sha256']
        assert record['preprocess_binary_sha256']==baseline['preprocess_binary_sha256']
        assert record['same_fitted_partition'] and len(record['native_builds'])==3
        assert all(v['sql_parity'] for v in record['summary_sql_validation'].values())
        assert len(record['summary_sql_validation'])==3
        assert record['synopsis_bytes']<=record['configuration']['synopsis_budget_bytes']
        for name,meta in record['state_files'].items():
            assert sha(name)==meta['sha256'] and Path(name).stat().st_size==meta['bytes']
        q=[];lat=[];observations=0
        for i,row in enumerate(record['rows']):
            assert row['index']==i and row['reference_verified'] and row['error'] is None
            assert (row['sql'],row['truth'])==(manifest['rows'][i]['sql'],manifest['rows'][i]['truth'])
            assert len(row['ce_seconds'])==len(row['repeated_values'])==7
            assert all(t>0 and math.isfinite(t) for t in row['ce_seconds'])
            a,b=max(row['estimate'],1),max(row['truth'],1)
            assert math.isclose(max(a/b,b/a),row['qerror'],rel_tol=1e-12)
            assert all(math.isclose(v,row['reference_estimate'],rel_tol=1e-8,abs_tol=1e-6) for v in row['repeated_values'])
            q.append(row['qerror']);lat.append(statistics.median(row['ce_seconds'])*1000);observations+=7
        if strategy in ('degree_preserved','serial_voptimal'):
            method='spectral_cc' if strategy=='degree_preserved' else 'serial_voptimal_cc'
            old=read(ROOT/'skew2_study/results_20261126/seed17_rho0.95_beta0.5'/method/'attempt01/result.json')
            for new,previous in zip(record['rows'],old['rows']):
                assert math.isclose(new['estimate'],previous['observations'][0]['estimate'],rel_tol=1e-12)
        builds=record['native_builds']
        row=dict(dataset='SKEW',strategy=strategy,name=record['name'],queries=64,
            mean_ce_ms=statistics.mean(lat),median_ce_ms=statistics.median(lat),p95_ce_ms=quantile(lat,.95),p99_ce_ms=quantile(lat,.99),
            mean_qerror=statistics.mean(q),median_qerror=statistics.median(q),p95_qerror=quantile(q,.95),p99_qerror=quantile(q,.99),
            partition_build_s=statistics.median(sum(b.get(k,0) for k in ['domain_statistics','profiles','partition_fit']) for b in builds),
            conditional_build_s=statistics.median(b['conditional_counts'] for b in builds),synopsis_build_s=statistics.median(b['total'] for b in builds),
            synopsis_bytes=record['synopsis_bytes'],synopsis_cap_bytes=record['configuration']['synopsis_budget_bytes'],blocks=record['blocks']['key'],
            summary_atoms=sum(r['conditional_coverage']['summary_atoms'] for r in record['rows']),
            total_atoms=sum(r['conditional_coverage']['total_atoms'] for r in record['rows']))
        rows.append(row);checks.append(dict(strategy=strategy,result_sha256=sha(path),queries=64,timed_calls=observations))
    assert len({row['synopsis_cap_bytes'] for row in rows})==1
    with (output/'comparison.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    save(output/'statistics.json',dict(dataset='SKEW',rows=rows))
    save(output/'validation.json',dict(status='passed',strategies=STRATEGIES,runs=11,query_estimates=704,
        timed_calls=4928,independent_summary_sql_tables=33,all_references_verified=True,
        same_per_dataset_byte_cap=True,same_historical_native_binaries=True,
        existing_spectral_and_serial_estimates_reproduced=True,checks=checks))
    lines=['# SKEW: partition strategies with conditional counts','',
        'Fixed SKEW (seed 17, rho 0.95, beta 0.5). Same eleven strategies and compiled native implementation as manuscript Table 4. '
        'Every strategy uses CC, at most 64 blocks/domain, 8192 block-stratified fallback rows/table and the shared 885573-byte cap. '
        'Partitions can change fallback rows and retained summaries; this is the same fixed-policy pipeline comparison, not identical samples.','',
        'CE includes IR serialization, native parsing, preparation and evaluation, excluding synopsis loading and the common SQL frontend. '
        'Mean CE averages per-query medians of seven timed calls after two warmups. Q-error statistics aggregate the 64 query errors, '
        'using floor-at-one and linear quantiles. All summaries match SQL and all estimates/coverage match independent NumPy evaluation.','',
        '| Partition strategy | Coverage | Mean CE (ms) | Q mean | Q median | Q p95 | Q p99 |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for row in rows:
        lines.append('| '+row['name']+' | 64/64 | '+' | '.join(f'{row[k]:.6g}' for k in ['mean_ce_ms','mean_qerror','median_qerror','p95_qerror','p99_qerror'])+' |')
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    print('VALIDATED: 11 strategies; 704 independent query checks; 4928 timed calls; 33 SQL-checked summaries',flush=True)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);a=p.parse_args();report(a.output)
