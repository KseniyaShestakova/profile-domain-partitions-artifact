"""Audit the paired ten-seed SKEW frequency-provider comparison."""
import csv
import json
import math
from pathlib import Path
import statistics
from frequency_ten_seeds import ROOT,DATA,sha,read,save

KEYS=('build_seconds','state_mib','mean_ce_ms','q_mean','q_median','q_p95','q_p99')
METHODS=('conditional','block','block_matched')
def quantile(a,p):
    a=sorted(a);x=(len(a)-1)*p;lo=math.floor(x);hi=math.ceil(x)
    return a[lo]+(a[hi]-a[lo])*(x-lo)
def close(a,b):assert math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-7),(a,b)


def report(output):
    output=Path(output);protocol=read(output/'protocol.json');manifest=read(DATA/'manifest.json')
    records=[];computed={m:[] for m in METHODS};rows=[]
    for seed in protocol['seeds']:
        path=output/str(seed)/'result.json';d=read(path)
        assert d['status']=='complete' and d['same_partitions_verified'] and d['seed']==seed
        assert .999<=d['allocation']['fill']<=1
        evidence=read(path.parent/'sql_summary_validation.json');assert len(evidence)==3
        assert all(v['sql_parity'] for v in evidence.values())
        for method in METHODS:
            raw=d['rows'][method];assert len(raw)==64
            q=[];lat=[]
            for index,r in enumerate(raw):
                assert (r['index'],r['sql'],r['truth'])==(index,manifest['rows'][index]['sql'],manifest['rows'][index]['truth'])
                assert r['reference_verified'];close(r['estimate'],r['reference_estimate'])
                assert len(r['estimation_timings'])==7 and all(t>0 for t in r['estimation_timings'])
                close(r['estimation_seconds'],statistics.median(r['estimation_timings']))
                a,b=max(r['estimate'],1),max(r['truth'],1);error=max(a/b,b/a);close(error,r['qerror'])
                q.append(error);lat.append(r['estimation_seconds']*1000)
            build=d['final_builds'][method];state=Path(build['state']);counts=Path(str(state)+'.counts')
            assert sha(state)==build['state_sha256'] and sha(counts)==build['counts_sha256']
            size=state.stat().st_size+counts.stat().st_size;assert size==build['state_bytes']
            values=dict(build_seconds=build['native_stages']['total']+build['compaction']['compaction_seconds'],
                state_mib=size/2**20,mean_ce_ms=statistics.mean(lat),q_mean=statistics.mean(q),q_median=statistics.median(q),
                q_p95=quantile(q,.95),q_p99=quantile(q,.99))
            for k in KEYS:close(values[k],d['metrics'][method][k])
            computed[method].append(values);rows.append(dict(seed=seed,method=method,**values))
        cc=d['final_builds']['conditional']['state_bytes'];large=d['final_builds']['block_matched']['state_bytes']
        assert cc==d['allocation']['target_bytes'] and large==d['allocation']['selected_bytes'] and .999<=large/cc<=1
        records.append(dict(seed=seed,path=str(path),sha256=sha(path),fill=large/cc,selected_rows=d['allocation']['selected_rows']))
    means={m:{k:statistics.mean(v[k] for v in computed[m]) for k in KEYS} for m in METHODS}
    save(output/'comparison.json',dict(status='complete',dataset='SKEW',protocol=protocol,means=means,runs=records))
    with (output/'per_seed.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    save(output/'validation.json',dict(status='passed',seeds=protocol['seeds'],models=30,query_estimates=1920,
        timed_calls=13440,sql_checked_summaries=30,all_references_verified=True,paired_seeds=True,
        memory_fill_min=min(r['fill'] for r in records),memory_fill_max=max(r['fill'] for r in records),
        comparison_sha256=sha(output/'comparison.json')))
    lines=['# SKEW: filtered frequency estimation, ten paired sampling seeds','',
        'Same Table 6 protocol: CC+sampling, 8192-row sampling only, and sampling calibrated to at least 99.9% of each run\'s CC bytes. '
        'Data remain fixed at SKEW seed17/rho0.95/beta0.5; the ten seeds vary synopsis sampling only. '
        'Every column averages ten per-run statistics, including within-run q-error quantiles. Seven timed IR-to-estimate calls after two warmups; '
        'method order rotates and all three models are resident. Native construction plus compaction is measured; byte calibration is excluded.','',
        '| Strategy | Build (s) | State (MiB) | Mean CE (ms) | Q mean | Q median | Q p95 | Q p99 |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for method,label in zip(METHODS,['CC+sampling','Sampling only','Sampling only (larger budget)']):
        lines.append('| '+label+' | '+' | '.join(f'{means[method][k]:.6g}' for k in KEYS)+' |')
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    print('VALIDATED SKEW Table 6: 30 models, 1920 query estimates, 13440 timed calls',flush=True)


if __name__=='__main__':
    import sys
    report(Path(sys.argv[1]))
