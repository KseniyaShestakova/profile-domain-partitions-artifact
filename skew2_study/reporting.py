"""Read-only SKEW-2 aggregation, per-configuration reports and final audit."""
import csv
import hashlib
import json
import math
from pathlib import Path
import sys
import numpy as np

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import data as dataset
ORDER=['frequency_block','serial_voptimal_block','serial_voptimal_cc','spectral_block','spectral_cc',
       'duckdb','factorjoin','bayescard','deepdb','tkhist','lpbound','sumrdf','price','wanderjoin']
LABELS={'frequency_block':'Our Frequency Block','serial_voptimal_block':'Serial V-optimal + Block',
 'serial_voptimal_cc':'Serial V-optimal + CC','spectral_block':'Our Spectral Block','spectral_cc':'Our Spectral CC',
 'duckdb':'DuckDB','factorjoin':'FactorJoin','bayescard':'BayesCard','deepdb':'DeepDB','tkhist':'TKHist',
 'lpbound':'LpBound','sumrdf':'SumRDF','price':'PRICE','wanderjoin':'Wander Join',
 'factorjoin_optimized':'FactorJoin optimized (greedy100)','postgres':'PostgreSQL'}


def describe(values):
    if not values:return dict(mean=None,median=None,p95=None,p99=None)
    a=np.asarray(values,dtype=float);assert np.isfinite(a).all()
    return dict(mean=float(np.mean(a)),median=float(np.median(a)),p95=float(np.quantile(a,.95)),p99=float(np.quantile(a,.99)))


def report(output,manifest_path,final=False):
    output=Path(output).resolve();manifest_path=Path(manifest_path).resolve();manifest=json.loads(manifest_path.read_text())
    records={};paths={}
    for p in sorted(output.glob('seed*/*/attempt*/result.json')):
        r=json.loads(p.read_text());records[r['case'],r['method']]=r;paths[r['case'],r['method']]=p
    if final:audit(output,manifest_path,records,paths)
    supplement=output/'factorjoin_optimized_supplement'
    supplement_audit=supplement/'validation.json'
    order=list(ORDER)
    if supplement_audit.exists():
        validation=json.loads(supplement_audit.read_text())
        assert validation['status']=='passed' and validation['manifest_sha256']==dataset.sha(manifest_path)
        for configuration,digest in validation['result_hashes'].items():
            p=supplement/configuration/'result.json';assert dataset.sha(p)==digest
            r=json.loads(p.read_text());assert r['status']=='complete' and r['rho']==.95 and r['beta']==.5
            records[r['case'],r['method']]=r;paths[r['case'],r['method']]=p
        order.insert(order.index('factorjoin')+1,'factorjoin_optimized')
    pg=output/'postgres_supplement_20261127'
    if (pg/'validation.json').exists():
        validation=json.loads((pg/'validation.json').read_text());p=pg/'result.json'
        assert validation['status']=='passed' and validation['manifest_sha256']==dataset.sha(manifest_path)
        assert dataset.sha(p)==validation['result_sha256']
        r=json.loads(p.read_text());assert r['status']=='complete' and r['case']==4
        records[4,'postgres']=r;paths[4,'postgres']=p
        order.insert(order.index('duckdb')+1,'postgres')
    rows=[];specs=[]
    for method in order:
        for budget in ([1,10,100] if method=='wanderjoin' else [None]):
            for policy in (['single_call','median_of_three'] if method=='wanderjoin' else ['single_call']):
                label=LABELS[method]+(f' {budget} ms'+(' ×3 median' if policy=='median_of_three' else ' single') if budget else '')
                specs.append((method,budget,policy,label))
    for case in manifest['cases']:
        for family in ['all',*dataset.FAMILIES,'positive']:
            chosen={r['query'] for r in case['rows'] if family=='all' or family=='positive' and r['truth']>0 or r['family']==family}
            for method,budget,policy,label in specs:
                if method in ('factorjoin_optimized','postgres') and (case['case'],method) not in records:continue
                record=records.get((case['case'],method),{})
                observed=[r for r in record.get('rows',[]) if r['query'] in chosen and r['budget_ms']==budget]
                good=[r for r in observed if not r['error'] and len(r['observations'])==3]
                lat=[];ir=[];qe=[];false_zeros=0
                for r in good:
                    obs=r['observations']
                    if policy=='single_call':
                        lat.append(float(np.median([o['sql_to_estimate_seconds'] for o in obs]))*1000)
                        ir.append(float(np.median([o['ir_to_estimate_seconds'] for o in obs]))*1000)
                        qe.extend(o['qerror'] for o in obs);false_zeros+=sum(r['truth']>0 and o['estimate']==0 for o in obs)
                    else:
                        lat.append(sum(o['sql_to_estimate_seconds'] for o in obs)*1000)
                        ir.append(sum(o['ir_to_estimate_seconds'] for o in obs)*1000)
                        value=float(np.median([o['estimate'] for o in obs]));a,b=max(value,1.),max(float(r['truth']),1.)
                        qe.append(max(a/b,b/a));false_zeros+=r['truth']>0 and value==0
                item=dict(configuration=case['id'],case=case['case'],seed=case['seed'],rho=case['rho'],beta=case['beta'],family=family,
                    method=method,label=label,budget_ms=budget,policy=policy,expected_queries=len(chosen),successful_queries=len(good),
                    failed_or_missing=len(chosen)-len(good),observed_query_rows=len(observed),model_status=record.get('status','not_started'),
                    zero_truth_queries=sum(r['truth']==0 for r in case['rows'] if r['query'] in chosen),
                    qerror_observations=len(qe),positive_join_zero_predictions=int(false_zeros),
                    model_bytes=record.get('metrics',{}).get('serialized_state_bytes'))
                for prefix,values in [('latency_sql_ms',lat),('latency_ir_ms',ir),('qerror',qe)]:
                    item.update({prefix+'_'+k:v for k,v in describe(values).items()})
                rows.append(item)
    def fmt(v):return 'N/A' if v is None else f'{v:,.4g}'
    def table(case):
        lines=['| Method / policy | Coverage | Lat. mean | Lat. median | Lat. p95 | Lat. p99 | Q mean | Q median | Q p95 | Q p99 |',
               '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for row in rows:
            if row['case']!=case['case'] or row['family']!='all':continue
            values=[row[p+'_'+k] for p in ['latency_sql_ms','qerror'] for k in ['mean','median','p95','p99']]
            lines.append('| '+row['label']+f' | {row["successful_queries"]}/64 | '+' | '.join(map(fmt,values))+' |')
        lines.append('| FLAT | Unavailable | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |')
        return '\n'.join(lines)
    methodology=('Latency is milliseconds, including the common SQL frontend and adapter/backend planning/inference. '
        'For each query, latency is the median of three warm calls, then statistics aggregate across queries. '
        'Single-call q-error pools all individual observations. Wander Join ×3 uses the median estimate and summed three-call latency. '
        'Quantiles use NumPy linear interpolation; means are arithmetic. Empty answers use max(cardinality,1) clamping. '
        'Model loading/construction, untimed warmup and validation are excluded. Coverage is explicit; missing/failed queries are never imputed. '
        'Original external baselines retain SKEW-1 settings, with active supplied as a modeled filter attribute. Native methods use 64 blocks, '
        '8192 sample rows/table; CC variants share the same per-case Spectral Block byte cap. No target predicates train native models.')
    if supplement_audit.exists():
        methodology+=(' Optimized FactorJoin is added only for seeds 17/29/43 at rho=0.95, beta=0.5: greedy100, '
            'original 2D BN bounds, query-local parser/BN/intermediate-factor reuse. Each call estimates only the full-query mask '
            'and includes cache setup/teardown; there is no cross-query or cross-repetition answer cache. '
            'Reuse across multiple optimizer subplans is outside this single-query benchmark. '
            'Every optimized estimate matches uncached inference on the same greedy100 model; the original FactorJoin row uses greedy200.')
    if (pg/'validation.json').exists():
        methodology+=(' Standalone PostgreSQL 16.15 is added for SKEW (seed17/rho0.95/beta0.5), with statistics target 100, '
            'no indexes, key constraints or extended statistics, parallelism/JIT disabled, and fixed explicit ANALYZE statistics. '
            'The canonical integer data and equivalent integer literals preserve PostgreSQL column-statistics use. '
            'All 64 explained SQL statements match exact PostgreSQL grouped-join answers; the private server is stopped after validation.')
    header=['# SKEW-2: per-configuration estimation latency and q-error','',
        '**'+('Final validated campaign.' if final else 'INTERMEDIATE: campaign still running; incomplete coverage is shown.')+'**','',
        methodology,'',f'24 configurations, 64 queries each (1536 instances); total empty answers: {manifest["zero_truth_queries"]}. '
        'Each has three 61,095-row tables. Independent frequency-rank assignments, four query families, and active=1 in every atom.','',
        '| ρ | β | Seed 17 | Seed 29 | Seed 43 |','|---:|---:|---|---|---|']
    for rho in dataset.RHOS:
        for beta in dataset.BETAS:
            cases=[next(c for c in manifest['cases'] if c['rho']==rho and c['beta']==beta and c['seed']==seed) for seed in dataset.SEEDS]
            header.append(f'| {rho:g} | {beta:g} | '+' | '.join(f'[{c["id"]}]({c["id"]}.md)' for c in cases)+' |')
    header+=['','[CSV with per-family and positive-only results](statistics.csv) · [Structured JSON](statistics.json)','']
    for c in manifest['cases']:
        text=[f'# SKEW-2: seed {c["seed"]}, ρ={c["rho"]:g}, β={c["beta"]:g}','',
            f'Queries: 64; empty answers: {c["zero_truth_queries"]}. Each query filters active=1 on all participating tables.','',
            methodology,'',table(c),'','[All configurations](report.md) · [CSV including family breakdown](statistics.csv)']
        (output/(c['id']+'.md')).write_text('\n'.join(text)+'\n')
        header += [f'## {c["id"]}','',table(c),'']
    summaries=[dict(case=i,method=m,status=r['status'],successful_queries=sum(not q['error'] and len(q['observations'])==3 for q in r['rows']),
                    path=str(paths[i,m]),error=r.get('error')) for (i,m),r in records.items()]
    dataset.save(output/'statistics.json',dict(dataset='SKEW-2',final=final,manifest_sha256=dataset.sha(manifest_path),rows=rows,models=summaries))
    with (output/'statistics.csv').open('w') as stream:
        w=csv.DictWriter(stream,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    (output/'report.md').write_text('\n'.join(header)+'\n')


def audit(output,manifest_path,records=None,paths=None):
    manifest=json.loads(Path(manifest_path).read_text())
    if records is None:
        records={};paths={}
        for p in sorted(Path(output).glob('seed*/*/attempt*/result.json')):
            r=json.loads(p.read_text());records[r['case'],r['method']]=r;paths[r['case'],r['method']]=p
    assert len(records)==24*14,(len(records),336)
    import pandas as pd
    import duckdb
    sys.path.insert(0,str(HERE.parent/'synthetic_filter_shift'))
    from validate_baselines import grouped_sql
    total=0;native_checks=0;frontend_checks=0;bridge_checks=0;summary_tables=0;errors={};statuses={};hashes={}
    db=duckdb.connect();db.execute('SET threads=1')
    for (i,method),r in sorted(records.items()):
        path=paths[i,method];statuses[r['status']]=statuses.get(r['status'],0)+1
        assert r['status'] in ('complete','partial'),(path,r.get('error'))
        assert r['manifest_sha256']==dataset.sha(manifest_path)
        case=manifest['cases'][i];assert (r['seed'],r['rho'],r['beta'])==(case['seed'],case['rho'],case['beta'])
        assert r['input_and_frontend_parity'];frontend_checks+=64
        budgets=[1,10,100] if method=='wanderjoin' else [None]
        assert len(r['rows'])==64*len(budgets)
        assert {(q['query'],q['budget_ms']) for q in r['rows']}=={(j,b) for j in range(64) for b in budgets}
        if method in ('factorjoin','bayescard','deepdb'):
            transport=json.loads((path.parent/'transport.json').read_text());tables={}
            for t,meta in case['tables'].items():
                frame=pd.read_csv(Path(manifest_path).parent/meta['path'],dtype=np.int64)
                assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==meta['array_sha256'];tables[t]=frame
            tables['keydict']=pd.DataFrame({'k':np.arange(2048)})
            for t,frame in tables.items():db.register(transport['tables'][t],frame.rename(columns=transport['columns'][t]))
        for q in r['rows']:
            old=case['rows'][q['query']];assert (q['truth'],q['sql'],q['family'])==(old['truth'],old['sql'],old['family'])
            if q['error']:
                assert method not in ('spectral_block','spectral_cc','frequency_block','serial_voptimal_block','serial_voptimal_cc'),(path,q['error'])
                errors[method]=errors.get(method,0)+1;continue
            assert len(q['observations'])==3
            for o in q['observations']:
                assert math.isfinite(o['estimate']) and o['estimate']>=0
                a,b=max(o['estimate'],1.),max(float(q['truth']),1.)
                assert math.isclose(o['qerror'],max(a/b,b/a),rel_tol=1e-12)
                assert o['frontend_seconds']>0 and o['ir_to_estimate_seconds']>0
                assert math.isclose(o['frontend_seconds']+o['ir_to_estimate_seconds'],o['sql_to_estimate_seconds'],abs_tol=1e-12);total+=1
                if 'independent_estimate' in q:
                    np.testing.assert_allclose(o['estimate'],q['independent_estimate'],rtol=1e-9,atol=1e-6);native_checks+=1
            if method in ('factorjoin','bayescard','deepdb'):
                assert int(db.execute(grouped_sql(q['transport_sql'])).fetchone()[0])==old['truth'];bridge_checks+=1
        if method in ('spectral_cc','serial_voptimal_cc'):
            assert r['metrics']['serialized_state_bytes']<=r['metrics']['synopsis_budget_bytes']
            summary_tables+=len(r['summary_sql_validation'])
        for name,meta in r['metrics'].get('state_files',{}).items():
            assert Path(name).stat().st_size==meta['bytes'] and dataset.sha(name)==meta['sha256']
        hashes[str(path)]=dataset.sha(path)
        print('AUDIT',i,method,flush=True)
    assert native_checks==24*5*64*3
    assert summary_tables==24*2*3
    result=dict(status='passed',configurations=24,methods=14,models=len(records),timed_observations=total,
        native_independent_checks=native_checks,frontend_checks=frontend_checks,bridge_sql_truth_checks=bridge_checks,
        exact_summary_table_checks=summary_tables,query_failures=errors,model_statuses=statuses,
        dataset_grouped_sql_truth_checks=manifest['validation']['independent_grouped_sql_truth_checks'],
        source_hashes=hashes,neighbor_hold=str(HERE.parent/'full_scale_benchmark/results/skew2_coordination_20261126.json'))
    dataset.save(Path(output)/'validation.json',result)
    print('VALIDATED',json.dumps({k:v for k,v in result.items() if k!='source_hashes'}),flush=True)


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=HERE/'results_20261126')
    p.add_argument('--manifest',type=Path,default=HERE.parent/'datasets/SKEW-2/manifest.json')
    p.add_argument('--audit',action='store_true');a=p.parse_args()
    if a.audit:audit(a.output,a.manifest)
    else:report(a.output,a.manifest,final=True)
