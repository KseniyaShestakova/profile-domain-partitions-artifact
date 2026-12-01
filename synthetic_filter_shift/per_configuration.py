"""SKEW-1 statistics separately for every seed/dependence configuration.

Read-only aggregation of validated raw observations. No estimator is rerun.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import numpy as np

HERE=Path(__file__).resolve().parent
ORDER=['frequency_block','serial_voptimal_block','serial_voptimal_cc','spectral_block','spectral_cc',
       'duckdb','factorjoin','bayescard','deepdb','tkhist','lpbound','sumrdf','price','wanderjoin']
LABELS={'frequency_block':'Our Frequency Block','serial_voptimal_block':'Serial V-optimal + Block',
    'serial_voptimal_cc':'Serial V-optimal + CC','spectral_block':'Our Spectral Block','spectral_cc':'Our Spectral CC',
    'duckdb':'DuckDB','factorjoin':'FactorJoin','bayescard':'BayesCard','deepdb':'DeepDB','tkhist':'TKHist',
    'lpbound':'LpBound','sumrdf':'SumRDF','price':'PRICE','wanderjoin':'Wander Join'}


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def describe(a):
    if not a:return dict(mean=None,median=None,p95=None,p99=None)
    a=np.asarray(a,dtype=float);assert np.isfinite(a).all()
    return dict(mean=float(np.mean(a)),median=float(np.median(a)),p95=float(np.quantile(a,.95)),p99=float(np.quantile(a,.99)))


def run(args):
    root=HERE.parent;output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    reference_path=HERE/'results_20261124/results.json';reference=json.loads(reference_path.read_text())
    previous_path=HERE/'serial_voptimal_20261126/combined_statistics.json'
    previous=json.loads(previous_path.read_text())
    original_path=Path(previous['original_statistics']);original=json.loads(original_path.read_text())
    assert sha(original_path)==previous['original_statistics_sha256']
    expected_sources={**original['source_hashes'],**previous['serial_source_hashes']}
    assert len(expected_sources)==168
    manifest=json.loads((root/'datasets/SKEW-1/manifest.json').read_text())
    variant_names={(v['seed'],float(v['dependence'])):v['id'] for v in manifest['variants']}
    records={};source_hashes={};observation_count=0;observation_checks=0
    for name,expected in expected_sources.items():
        path=Path(name);assert sha(path)==expected,('Changed raw evidence',path)
        r=json.loads(path.read_text());assert r['status'] in ('complete','partial')
        assert r['reference_sha256']==sha(reference_path)
        key=(r['case'],r['method']);assert key not in records
        assert r['method'] in ORDER
        case=reference['runs'][r['case']]
        assert (case['seed'],case['strength'])==(r['seed'],r['strength'])
        budgets=[1,10,100] if r['method']=='wanderjoin' else [None]
        assert {(q['query'],q['budget_ms']) for q in r['rows']}=={(q,b) for q in range(48) for b in budgets}
        assert len(r['rows'])==48*len(budgets)
        for q in r['rows']:
            old=case['rows'][q['query']]
            assert (q['truth'],q['sql'],q['family'])==(old['truth'],old['sql'],old['family'])
            if q['error']:continue
            assert len(q['observations'])==3
            for o in q['observations']:
                a,b=max(o['estimate'],1.),max(float(q['truth']),1.)
                assert math.isclose(o['qerror'],max(a/b,b/a),rel_tol=1e-12)
                assert o['frontend_seconds']>0 and o['ir_to_estimate_seconds']>0
                assert math.isclose(o['frontend_seconds']+o['ir_to_estimate_seconds'],o['sql_to_estimate_seconds'],abs_tol=1e-12)
                observation_count+=1;observation_checks+=3
        records[key]=r;source_hashes[name]=expected
    assert len(records)==12*len(ORDER) and observation_count==27000
    specs=[]
    for method in ORDER:
        for budget in ([1,10,100] if method=='wanderjoin' else [None]):
            for policy in (['single_call','median_of_three'] if method=='wanderjoin' else ['single_call']):
                label=LABELS[method]
                if budget is not None:label+=f' {budget} ms'+(' ×3 median' if policy=='median_of_three' else ' single')
                specs.append((method,budget,policy,label))
    common=None
    for method,budget,_,_ in specs:
        success={(i,q['query']) for (i,m),r in records.items() if m==method for q in r['rows']
                 if q['budget_ms']==budget and not q['error']}
        common=success if common is None else common&success
    assert len(common)==384

    def aggregate(spec,selector):
        method,budget,policy,label=spec
        rows=[q for (i,m),r in records.items() if m==method for q in r['rows']
              if q['budget_ms']==budget and selector(i,q)]
        good=[q for q in rows if not q['error']]
        sql=[];ir=[];errors=[];false_zeros=0
        for q in good:
            obs=q['observations']
            if policy=='single_call':
                sql.append(float(np.median([o['sql_to_estimate_seconds'] for o in obs]))*1000)
                ir.append(float(np.median([o['ir_to_estimate_seconds'] for o in obs]))*1000)
                errors.extend(o['qerror'] for o in obs)
                false_zeros+=sum(q['truth']>0 and o['estimate']==0 for o in obs)
            else:
                sql.append(sum(o['sql_to_estimate_seconds'] for o in obs)*1000)
                ir.append(sum(o['ir_to_estimate_seconds'] for o in obs)*1000)
                value=float(np.median([o['estimate'] for o in obs]));truth=max(float(q['truth']),1.)
                value=max(value,1.);errors.append(max(value/truth,truth/value))
                false_zeros+=q['truth']>0 and value==1. and float(np.median([o['estimate'] for o in obs]))==0
        result=dict(method=method,label=label,budget_ms=budget,policy=policy,total_queries=len(rows),
            successful_queries=len(good),failures=len(rows)-len(good),zero_truth_queries=sum(q['truth']==0 for q in good),
            qerror_observations=len(errors),positive_join_zero_predictions=int(false_zeros))
        for prefix,values in [('latency_sql_ms',sql),('latency_ir_ms',ir),('qerror',errors)]:
            result.update({prefix+'_'+k:v for k,v in describe(values).items()})
        return result

    # Rebuild every existing pooled cohort from raw values. Quantiles must be
    # recomputed from observations, never averaged across per-case quantiles.
    def cohort_selector(cohort):
        if cohort=='All queries':return lambda i,q:True
        if cohort=='All positive-result queries':return lambda i,q:q['truth']>0
        if cohort=='Strong shifts (0.95)':return lambda i,q:reference['runs'][i]['strength']==.95
        if cohort=='Common successful subset':return lambda i,q:(i,q['query']) in common
        if cohort.startswith('Dependence '):
            rho=float(cohort.split()[-1]);return lambda i,q:reference['runs'][i]['strength']==rho
        if cohort.startswith('Family '):
            family=cohort.split()[-1];return lambda i,q:q['family']==family
        raise ValueError(cohort)
    numeric_checks=0
    for old in previous['rows']:
        spec=next(s for s in specs if s[:3]==(old['method'],old['budget_ms'],old['policy']))
        now=aggregate(spec,cohort_selector(old['cohort']))
        for key,value in now.items():
            if isinstance(value,(float,int)) and not isinstance(value,bool):
                assert math.isclose(value,old[key],rel_tol=1e-12,abs_tol=1e-12),(old['cohort'],key,value,old[key])
                numeric_checks+=1
    configuration_rows=[];case_info=[]
    for i,case in enumerate(reference['runs']):
        name=variant_names[case['seed'],float(case['strength'])]
        info=dict(case=i,configuration=name,seed=case['seed'],correlation=case['strength'],queries=48,
            zero_truth_queries=sum(q['truth']==0 for q in case['rows']),report=f'{name}.md')
        case_info.append(info)
        for family in ['all','aligned','disjoint','range']:
            for spec in specs:
                row=aggregate(spec,lambda j,q,case_id=i,f=family:j==case_id and (f=='all' or q['family']==f))
                assert row['total_queries']==(48 if family=='all' else 16)
                configuration_rows.append(dict(configuration=name,case=i,seed=case['seed'],correlation=case['strength'],family=family,**row))
    configuration_rows.sort(key=lambda r:(r['correlation'],r['seed'],['all','aligned','disjoint','range'].index(r['family']),
                                          next(j for j,s in enumerate(specs) if s[:3]==(r['method'],r['budget_ms'],r['policy']))))
    assert len(configuration_rows)==12*4*19
    definitions=previous['definitions']
    def fmt(value):return 'N/A' if value is None else f'{value:,.4g}'
    def table(name):
        lines=['| Method / policy | Coverage | Lat. mean | Lat. median | Lat. p95 | Lat. p99 | Q mean | Q median | Q p95 | Q p99 |',
               '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for r in configuration_rows:
            if r['configuration']!=name or r['family']!='all':continue
            values=[r[prefix+'_'+k] for prefix in ['latency_sql_ms','qerror'] for k in ['mean','median','p95','p99']]
            lines.append('| '+r['label']+f' | {r["successful_queries"]}/48 | '+' | '.join(map(fmt,values))+' |')
        lines.append('| FLAT | Unavailable | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |')
        return '\n'.join(lines)
    methodology=('Latencies are milliseconds from SQL through returned estimate, including the common frontend and '
        'adapter/backend work. Each query uses the median of three warm-call latencies; mean/median/p95/p99 then aggregate '
        'across queries. Single-call q-error pools three observations per successful query (144 at full coverage). '
        'Wander Join ×3 uses the median of three predictions and their summed latency (48 observations at full coverage). '
        'Means are arithmetic; quantiles use NumPy linear interpolation. Empty answers use max(cardinality,1) clamping. '
        'Model construction/loading and warmup are excluded. All values are recomputed from saved raw observations; '
        'no measurements were rerun. Serial V-optimal + Block and + CC are included. '
        'SumRDF covers 32/48 queries per configuration; PRICE covers 46/48. FLAT remains unavailable.')
    index=['# SKEW-1 results by generation configuration','',methodology,'',
           'Each configuration has three 61,095-row tables and 48 queries: 16 aligned, 16 different-cohort, and 16 range '
           '(24 two-table and 24 three-table joins). Configurations at correlation 1 have 16 empty answers; others have none. '
           'Small 48-query cohorts make p99 sensitive to individual queries.','',
           '| Correlation ρ | Seed 17 | Seed 29 | Seed 43 |','|---:|---|---|---|']
    for rho in [0,.5,.95,1]:
        entries=[next(c for c in case_info if c['seed']==seed and c['correlation']==rho) for seed in [17,29,43]]
        index.append(f'| {rho:g} | '+' | '.join(f'[{c["configuration"]}]({c["report"]})' for c in entries)+' |')
    index+=['','[Download CSV](statistics.csv) · [Structured JSON](statistics.json)','',
        'CSV/JSON contain both SQL-to-estimate and IR-to-estimate mean/median/p95/p99, coverage, and zero-answer counts. '
        'They additionally separate the aligned/different-cohort/range families within each of the 12 configurations. '
        'The tables below aggregate all 48 queries in each configuration.','']
    for c in sorted(case_info,key=lambda c:(c['correlation'],c['seed'])):
        heading=f'Correlation {c["correlation"]:g}, seed {c["seed"]}'
        detail=['# SKEW-1: '+heading,'',
            f'Configuration: `{c["configuration"]}`. Queries: **48**; empty answers: **{c["zero_truth_queries"]}**. '
            'Tables r, s, t: 61,095 rows each.','',methodology,'',table(c['configuration']),'',
            '[All configurations](report.md) · [CSV, including filter-family breakdown](statistics.csv)']
        (output/c['report']).write_text('\n'.join(detail)+'\n')
        index+=['## '+heading,'',f'Empty answers: {c["zero_truth_queries"]}/48.','',table(c['configuration']),'']
    validation=dict(status='passed',configurations=12,methods=14,method_policies=19,
        primary_configuration_rows=228,rows_with_family_breakdowns=len(configuration_rows),raw_model_records=len(records),
        timed_observations=observation_count,raw_observation_checks=observation_checks,
        reconstructed_previous_rows=len(previous['rows']),prior_numeric_statistics_checks=numeric_checks,
        coverage='All 48 query identities checked in each configuration, for all methods and budgets',
        measurements_rerun=False)
    index+=['## Validation','',
        f'Validated {len(records)} immutable raw model records and {observation_count:,} timed observations. '
        f'Reconstructed all {len(previous["rows"])} prior pooled-cohort rows and matched {numeric_checks:,} numeric '
        'statistics/counts. Dataset configuration, target SQL and exact-answer identities were checked. '
        'Source hashes and the complete audit are in statistics.json and validation.json.']
    (output/'report.md').write_text('\n'.join(index)+'\n')
    save(output/'statistics.json',dict(dataset='SKEW-1',definitions=definitions,configurations=case_info,
        rows=configuration_rows,source_hashes=source_hashes,reference_sha256=sha(reference_path),
        pooled_statistics_sha256=sha(previous_path),generator_sha256=sha(__file__),validation=validation))
    with (output/'statistics.csv').open('w') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(configuration_rows[0]));writer.writeheader();writer.writerows(configuration_rows)
    save(output/'validation.json',validation)
    print(output/'report.md');print(json.dumps(validation))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default=str(HERE/'per_configuration_20261126'))
    run(parser.parse_args())
