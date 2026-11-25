"""Generate JSON/CSV/Markdown/LaTeX from persisted per-query measurements."""
import csv
import json
import math
from pathlib import Path
import statistics
from freeze import ROOT, sha


def quantile(values,p):
    if not values:return None
    a=sorted(values);x=(len(a)-1)*p;i=int(x)
    return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(x-i)


def distribution(values):
    if not values:return dict(mean=None,gmean=None,p50=None,p95=None)
    return dict(mean=statistics.mean(values),gmean=math.exp(statistics.mean(math.log(x) for x in values)) if min(values)>0 else None,
                p50=quantile(values,.5),p95=quantile(values,.95))


def times(record):
    result={}
    for row in record.get('rows',[]):
        es=row.get('end_to_end',[])
        # Failed/censored repetitions are not successful observations.
        if es and all(e.get('status')=='ok' for e in es):
            result[(row['index'],row['sql'],row['truth'])]=statistics.median(e['total_seconds'] for e in es)
    return result


def summarize(record):
    good=[r for r in record.get('rows',[]) if r.get('estimate') is not None and math.isfinite(r['estimate']) and r['estimate']>=0]
    errors=[max(max(r['estimate'],1)/max(r['truth'],1),max(r['truth'],1)/max(r['estimate'],1)) for r in good]
    ce=[r['estimation_seconds']*1000 for r in good if r.get('estimation_seconds') is not None]
    t=times(record);metrics=record.get('metrics',{})
    censored=[]
    for r in record.get('rows',[]):
        es=r.get('end_to_end',[])
        if es and all(e.get('status') in ('ok','timeout') for e in es):
            censored.append(statistics.median(e['total_seconds'] for e in es)*1000)
    return dict(preprocessing_seconds=metrics.get('preprocessing_seconds'),
        synopsis_mib=metrics['serialized_state_bytes']/2**20 if metrics.get('serialized_state_bytes') is not None else None,
        ce_ms=distribution(ce),qerror=distribution(errors),e2e_ms=distribution([x*1000 for x in t.values()]),
        ce_coverage=len(good),e2e_coverage=len(t),query_count=record.get('total_query_count'),
        censored_e2e_lower_bound_ms=distribution(censored),
        timeout_queries=sum(any(e.get('status')=='timeout' for e in r.get('end_to_end',[])) for r in record.get('rows',[])))


def generate(manifest,out,reference=False):
    records={};rows=[]
    for job in manifest['jobs']:
        status='not_run';path=None
        if reference and job.get('reference_result'):
            path=ROOT/job['reference_result'];assert sha(path)==job['reference_sha256'];status='historical_reference'
        elif not reference:
            state=out/job['id']/'status.json'
            if state.exists():
                s=json.loads(state.read_text());status=s['status']
                if s.get('result'):
                    path=out/s['result']
                    if sha(path)!=s['result_sha256']:raise ValueError('Saved result was modified: '+str(path))
        row=dict(id=job['id'],dataset=job['dataset'],method=(job['method']+' / '+job['configuration']['partition_strategy'] if job['suite']=='partition_ablation' else job['method']),suite=job['suite'],status=status)
        if path:
            r=json.loads(path.read_text());records[job['id']]=r;row.update(summarize(r))
            field=job.get('preprocessing_metric_field','preprocessing_seconds')
            row['preprocessing_seconds']=r.get('metrics',{}).get(field)
            if reference:
                # The paper applied byte-identical mapping compaction after its
                # original timing run; preserve the explicitly selected size.
                selected=job.get('paper_metrics',{})
                row['synopsis_mib']=selected.get('state_mib',row['synopsis_mib'])
        rows.append(row)
    for row in rows:
        r=records.get(row['id']);cc=records.get(row['dataset']+'__conditional')
        paired=[]
        if r and cc:
            a,b=times(r),times(cc)
            paired=[a[k]/b[k] for k in a.keys()&b.keys() if b[k]>0]
        row['cc_speedup']=distribution(paired);row['matched_queries']=len(paired)
    out.mkdir(parents=True,exist_ok=True)
    (out/'comparison.json').write_text(json.dumps(dict(reference=reference,rows=rows),indent=2)+'\n')
    columns=['dataset','method','status','prep_s','synopsis_MiB','CE_mean_ms','CE_p50_ms','q_gmean','q_p50','q_p95','E2E_mean_ms','CE_coverage','E2E_coverage','speedup_gmean','speedup_p50','speedup_p95','matched']
    flat=[]
    for r in rows:
        flat.append([r['dataset'],r['method'],r['status'],r.get('preprocessing_seconds'),r.get('synopsis_mib'),
            r.get('ce_ms',{}).get('mean'),r.get('ce_ms',{}).get('p50'),r.get('qerror',{}).get('gmean'),r.get('qerror',{}).get('p50'),r.get('qerror',{}).get('p95'),r.get('e2e_ms',{}).get('mean'),
            f"{r.get('ce_coverage',0)}/{manifest['datasets'][r['dataset']]['query_count']}",f"{r.get('e2e_coverage',0)}/{manifest['datasets'][r['dataset']]['query_count']}",
            *[r['cc_speedup'][k] for k in ('gmean','p50','p95')],r['matched_queries']])
    with (out/'comparison.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(columns);w.writerows(flat)
    fmt=lambda x:'--' if x is None else (f'{x:.3f}' if isinstance(x,float) else str(x))
    lines=['# '+('Historical reference' if reference else 'Fresh server measurements'),'',
        'E2E and speed-ups below use successful matched queries only. Censored lower-bound distributions are separate in comparison.json. Missing results remain missing.','']
    tex=[]
    for d in manifest['datasets']:
        lines += ['## '+d,'','| '+' | '.join(columns[1:])+' |','|'+'---|'*(len(columns)-1)]
        tex += ['% '+d,r'\begin{tabular}{'+'l'* (len(columns)-1)+'}']
        for row in flat:
            if row[0]!=d:continue
            lines.append('| '+' | '.join(map(fmt,row[1:]))+' |')
            tex.append(' & '.join(fmt(x).replace('_',r'\_') for x in row[1:])+r' \\')
        lines.append('');tex.append(r'\end{tabular}')
    (out/'REPORT.md').write_text('\n'.join(lines)+'\n')
    (out/'comparison.tex').write_text('\n'.join(tex)+'\n')

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--reference',action='store_true');p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();generate(json.loads((Path(__file__).parent/'manifest.json').read_text()),a.output,a.reference)
