"""Report mean/median/p95/p99 from raw synthetic observations, without refitting.

The optional frequency measurement fills the only missing deployed-method
latency cohort, from frozen native states, under the common benchmark lock.
"""
import argparse
import ctypes as C
import csv
import json
import math
from pathlib import Path
import platform
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import costs
import baselines
from run import workload
from common import qerror,query_text
from adapters.local import Ours
from build_paths import native_library
import native_api as native
import numpy as np

LABELS={'frequency_block':'Our Frequency Block','spectral_block':'Our Spectral Block',
    'spectral_cc':'Our Spectral CC','duckdb':'DuckDB','factorjoin':'FactorJoin',
    'bayescard':'BayesCard','deepdb':'DeepDB','tkhist':'TKHist','lpbound':'LpBound',
    'sumrdf':'SumRDF','price':'PRICE','wanderjoin':'Wander Join'}
ORDER=['frequency_block',*costs.METHODS]


def measure_frequency(args):
    reference_path=Path(args.reference).resolve();reference=json.loads(reference_path.read_text())
    output=Path(args.output).resolve()/'frequency_latency';output.mkdir(parents=True,exist_ok=True)
    queries=[q for _,q in workload()]
    for i,case in enumerate(reference['runs']):
        path=output/f'case{i:02d}.json'
        if path.exists():
            saved=json.loads(path.read_text())
            assert saved['status']=='complete' and saved['driver_sha256']==baselines.digest(__file__)
            continue
        directory=reference_path.parent/f'seed{case["seed"]}_dependence{case["strength"]:g}'/'frequency_block'
        metrics=json.loads((directory/'metrics.json').read_text());state=directory/'synopsis.txt'
        assert baselines.digest(native_library())==metrics['native_library_sha256']
        model=Ours.__new__(Ours);model.lib=native.lib;model.handle=C.c_void_p();model.cache=C.c_size_t();model.metrics=dict(metrics)
        model.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)];model.lib.ce_session_open.restype=C.c_int
        model.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
        model.lib.ce_session_estimate.restype=C.c_int;model.lib.ce_session_close.argtypes=[C.c_void_p]
        record=dict(case=i,method='frequency_block',seed=case['seed'],strength=case['strength'],status='running',rows=[],
            driver_sha256=baselines.digest(__file__),reference_sha256=baselines.digest(reference_path),repeats=3,
            environment=dict(python=sys.version,platform=platform.platform()),
            state=dict(path=str(state),bytes=state.stat().st_size,sha256=baselines.digest(state)),
            timing_scope='Same common SQL frontend, warmup and three timed calls as costs.py; frozen frequency model; additional serial measurement session')
        native.call('ce_session_open',str(state).encode(),C.byref(model.handle))
        try:
            for old,query in zip(case['rows'],queries):
                assert query_text(costs.compile_sql(old['sql']))==query_text(query)
                model.estimate(costs.compile_sql(old['sql']))
                observations=[]
                for _ in range(3):
                    start=time.perf_counter_ns();compiled=costs.compile_sql(old['sql']);parsed=time.perf_counter_ns()
                    value=float(model.estimate(compiled));finished=time.perf_counter_ns()
                    np.testing.assert_allclose(value,old['estimates']['frequency_block'],rtol=1e-9,atol=1e-6)
                    observations.append(dict(estimate=value,qerror=qerror(value,old['truth']),
                        frontend_seconds=(parsed-start)/1e9,ir_to_estimate_seconds=(finished-parsed)/1e9,
                        sql_to_estimate_seconds=(finished-start)/1e9))
                record['rows'].append(dict(query=old['query'],sql=old['sql'],truth=old['truth'],family=old['family'],
                    budget_ms=None,error=None,observations=observations))
                baselines.save(path,record)
            record['status']='complete';record['metrics']=model.metrics;baselines.save(path,record)
            print('Timed frequency case',i,flush=True)
        finally:model.close()


def describe(values):
    if not values:return dict(mean=None,median=None,p95=None,p99=None)
    a=np.asarray(values,dtype=float);assert np.isfinite(a).all()
    return dict(mean=float(np.mean(a)),median=float(np.median(a)),p95=float(np.quantile(a,.95)),p99=float(np.quantile(a,.99)))


def label(method,budget,policy):
    if method!='wanderjoin':return LABELS[method]
    return f'Wander Join {budget} ms'+(' ×3 median' if policy=='median_of_three' else ' single')


def report(args):
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    reference_path=Path(args.reference).resolve();reference=json.loads(reference_path.read_text())
    measured=Path(args.measurements).resolve()
    validation=json.loads((measured/'validation.json').read_text());assert validation['status']=='passed'
    assert validation['measurement_driver_sha256']==baselines.digest(costs.__file__)
    paths=sorted(measured.glob('case*/*/result.json'))+sorted((output/'frequency_latency').glob('case*.json'))
    records=[];identities={};manifest={};successful={};checks=0
    for path in paths:
        r=json.loads(path.read_text());assert r['status'] in ('complete','partial')
        assert r['reference_sha256']==baselines.digest(reference_path)
        key=(r['case'],r['method']);assert key not in identities;identities[key]=r
        case=reference['runs'][r['case']];assert (r['seed'],r['strength'])==(case['seed'],case['strength'])
        for row in r['rows']:
            old=case['rows'][row['query']]
            assert (row['sql'],row['truth'],row['family'])==(old['sql'],old['truth'],old['family'])
            if row['error']:continue
            assert len(row['observations'])==3
            for o in row['observations']:
                assert o['qerror']==qerror(o['estimate'],row['truth'])
                assert o['frontend_seconds']>0 and o['ir_to_estimate_seconds']>0
                assert math.isclose(o['frontend_seconds']+o['ir_to_estimate_seconds'],o['sql_to_estimate_seconds'],abs_tol=1e-12)
                if r['method']=='frequency_block':
                    np.testing.assert_allclose(o['estimate'],old['estimates']['frequency_block'],rtol=1e-9,atol=1e-6)
                    checks+=1
            successful.setdefault(r['method'],set()).add((r['case'],row['query']))
        records.append(r);manifest[str(path)]=baselines.digest(path)
    assert len(records)==144,len(records)
    assert checks==1728
    all_ids={(i,row['query']) for i,case in enumerate(reference['runs']) for row in case['rows']}
    common=set.intersection(*(successful[m] for m in ORDER))
    # Budget failures would require per-budget intersections; current audit
    # confirms that every XDB query succeeds at each budget.
    assert len(common)==384
    selectors=[('All queries',lambda c,r:True),
        ('All positive-result queries',lambda c,r:r['truth']>0),
        ('Strong shifts (0.95)',lambda c,r:c['strength']==.95),
        ('Common successful subset',lambda c,r:(reference['runs'].index(c),r['query']) in common)]
    # Use identity rather than list equality for efficient common-cohort lookup.
    case_indices={id(c):i for i,c in enumerate(reference['runs'])}
    selectors[-1]=('Common successful subset',lambda c,r:(case_indices[id(c)],r['query']) in common)
    for strength in reference['configuration']['strengths']:
        selectors.append((f'Dependence {strength:g}',lambda c,r,s=strength:c['strength']==s))
    for family in ('aligned','disjoint','range'):
        selectors.append((f'Family {family}',lambda c,r,f=family:r['family']==f))
    summaries=[]
    for cohort,select in selectors:
        selected={(i,row['query']) for i,c in enumerate(reference['runs']) for row in c['rows'] if select(c,row)}
        for method in ORDER:
            budgets=[1,10,100] if method=='wanderjoin' else [None]
            for budget in budgets:
                for policy in (['single_call','median_of_three'] if method=='wanderjoin' else ['single_call']):
                    matching=[row for r in records if r['method']==method for row in r['rows']
                              if row['budget_ms']==budget and (r['case'],row['query']) in selected]
                    good=[r for r in matching if not r['error']]
                    ir=[];online=[];errors=[];false_zeros=0
                    for row in good:
                        obs=row['observations']
                        if policy=='single_call':
                            online.append(float(np.median([o['sql_to_estimate_seconds'] for o in obs]))*1000)
                            ir.append(float(np.median([o['ir_to_estimate_seconds'] for o in obs]))*1000)
                            errors.extend(o['qerror'] for o in obs)
                            false_zeros+=sum(row['truth']>0 and o['estimate']==0 for o in obs)
                        else:
                            online.append(sum(o['sql_to_estimate_seconds'] for o in obs)*1000)
                            ir.append(sum(o['ir_to_estimate_seconds'] for o in obs)*1000)
                            prediction=float(np.median([o['estimate'] for o in obs]))
                            errors.append(qerror(prediction,row['truth']))
                            false_zeros+=row['truth']>0 and prediction==0
                    assert len(matching)==len(selected),(cohort,method,budget,len(matching),len(selected))
                    item=dict(cohort=cohort,method=method,label=label(method,budget,policy),budget_ms=budget,policy=policy,
                        total_queries=len(selected),successful_queries=len(good),failures=len(matching)-len(good),
                        zero_truth_queries=sum(row['truth']==0 for row in good),qerror_observations=len(errors),
                        positive_join_zero_predictions=int(false_zeros))
                    for prefix,values in [('latency_sql_ms',online),('latency_ir_ms',ir),('qerror',errors)]:
                        item.update({prefix+'_'+k:v for k,v in describe(values).items()})
                    summaries.append(item)
    # Independently match existing medians/p95, without using rounded reports.
    old=json.loads((measured/'comparison.json').read_text())['rows'];matches=0
    for prior in old:
        cohort='All queries' if prior['strength']=='all' else f'Dependence {prior["strength"]:g}'
        row=next(s for s in summaries if s['cohort']==cohort and s['method']==prior['method'] and s['budget_ms']==prior['budget_ms'] and s['policy']==prior['policy'])
        for new_key,old_key in [('qerror_median','qerror_median'),('qerror_p95','qerror_p95'),
                ('latency_sql_ms_median','sql_ms_median'),('latency_sql_ms_p95','sql_ms_p95'),('latency_ir_ms_median','ir_ms_median')]:
            assert math.isclose(row[new_key],prior[old_key],rel_tol=1e-12,abs_tol=1e-12),(new_key,row,prior)
            matches+=1
    result=dict(definitions=dict(latency='Across per-query median of 3 warm calls, milliseconds; ensemble uses sum of 3 calls',
        qerror='Single-call policies: pooled individual-call q-errors; ensemble: q-error of median of three estimates',
        quantiles='NumPy linear interpolated empirical quantiles; arithmetic means',
        zeros='q-error=max(max(estimate,1)/max(truth,1), max(truth,1)/max(estimate,1))'),rows=summaries,
        source_hashes=manifest,reference_sha256=baselines.digest(reference_path),generator_sha256=baselines.digest(__file__))
    baselines.save(output/'statistics.json',result)
    with (output/'statistics.csv').open('w') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(summaries[0]));writer.writeheader();writer.writerows(summaries)
    def fmt(x):return 'N/A' if x is None else f'{x:,.4g}'
    def table(cohort,prefix):
        rows=[r for r in summaries if r['cohort']==cohort]
        lines=['| Method / policy | Coverage | Mean | Median | p95 | p99 |',
               '|---|---:|---:|---:|---:|---:|']
        for row in rows:
            lines.append('| '+row['label']+' | '+f'{row["successful_queries"]}/{row["total_queries"]}'+' | '+
                ' | '.join(fmt(row[prefix+'_'+q]) for q in ('mean','median','p95','p99'))+' |')
        lines.append('| FLAT | Unavailable | N/A | N/A | N/A | N/A |')
        return '\n'.join(lines)
    lines=['# Synthetic workload: full latency and q-error statistics','',
        '576 queries: three seeds × four dependence settings × 48 query templates. '
        'The full workload includes 48 empty joins. The strong-shift subset contains 144 positive-result queries. '
        'Coverage is shown explicitly; failures are not replaced with predictions.','',
        'Latency uses the median of three warm calls per query, then arithmetic mean/median/p95/p99 across queries. '
        'SQL latency includes the common SQL parser, numeric IR construction, adapter conversion, backend planning/inference '
        'and returned estimate. IR latency excludes only the common frontend. Model loading, construction and warmup are excluded. '
        'Single-call q-error pools all three individual calls, matching the preceding timing report; this gives every query equal weight. '
        'For deterministic methods the three values coincide. Wander Join ×3 uses the median prediction and the sum of three measured call durations. '
        'Quantiles use NumPy linear interpolation.','',
        'Zero answers use max(cardinality,1) clamping. Large means/p99 can reflect positive predictions on empty joins; '
        'the positive-only appendix separates this effect. SumRDF supports equality only (384/576). '
        'PRICE has 24 original-feature failures (552/576). FLAT has no available relational pipeline. '
        'Frequency Block is newly timed from its frozen state in an additional exclusive session; the other timings are unchanged.','',
        '## Entire synthetic workload — SQL-to-estimate latency (ms)','',table('All queries','latency_sql_ms'),'',
        '## Entire synthetic workload — q-error','',table('All queries','qerror'),'',
        '## Strong shifts (dependence 0.95) — SQL-to-estimate latency (ms)','',table('Strong shifts (0.95)','latency_sql_ms'),'',
        '## Strong shifts (dependence 0.95) — q-error','',table('Strong shifts (0.95)','qerror'),'',
        '## Positive-result queries only — q-error (528 queries)','',table('All positive-result queries','qerror'),'',
        '## Common successful subset — SQL-to-estimate latency (ms)','',
        'These 384 equality queries succeed for every measured method and budget; this is a matched-coverage comparison.','',
        table('Common successful subset','latency_sql_ms'),'',
        '## Common successful subset — q-error','',table('Common successful subset','qerror'),'',
        '## Entire synthetic workload — IR-to-estimate latency (ms)','',table('All queries','latency_ir_ms'),'',
        '## Strong shifts (dependence 0.95) — IR-to-estimate latency (ms)','',table('Strong shifts (0.95)','latency_ir_ms'),'',
        '## Diagnostic full-data controls (accuracy only)','',
        'The following use exact unfiltered truth/selectivities or full-data block counts. They are diagnostic controls, '
        'not deployed baseline models; no estimation latency was benchmarked.','',
        '| Control | Queries | Mean q-error | Median | p95 | p99 | Latency |','|---|---:|---:|---:|---:|---:|---|']
    for method in ('global_scaled_oracle','frequency_block_full_counts','spectral_block_full_counts'):
        values=[r['qerrors'][method] for c in reference['runs'] for r in c['rows']];s=describe(values)
        lines.append('| '+method+' | 576 | '+' | '.join(fmt(s[k]) for k in ('mean','median','p95','p99'))+' | Not measured |')
    lines+=['','## Validation and scope','',
        f'Original measurement audit: {validation["timed_observations"]:,} timed observations across 132 model jobs. '
        f'Additional Frequency Block audit: {checks:,} frozen-prediction checks over 576 queries. '
        f'This report matches {matches} prior unrounded median/p95 statistics independently. '
        'CSV/JSON include every dependence level, filter family, positive-only and common-subset cohorts, plus source hashes. '
        'Model/data generation and inference code are unchanged. The existing learned-model dictionary bridge is retained. '
        'No optimizer execution, matched-resource or general-workload superiority claim is made.']
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    # Short table files are convenient for direct review and copying.
    (output/'overall_tables.md').write_text(table('All queries','latency_sql_ms')+'\n\n'+table('All queries','qerror')+'\n')
    baselines.save(output/'validation.json',dict(status='passed',raw_model_records=len(records),
        frequency_frozen_prediction_checks=checks,prior_statistics_matches=matches,common_queries=len(common),
        total_queries=len(all_ids),source_files=len(manifest)))
    print(output/'report.md');print('Validated',len(records),'model records and',matches,'prior statistics')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',default=str(HERE/'results_20261124/results.json'))
    parser.add_argument('--measurements',default=str(HERE/'costs_20261124_v2'))
    parser.add_argument('--output',default=str(HERE/'full_statistics_20261126'))
    parser.add_argument('--measure-frequency',action='store_true')
    args=parser.parse_args()
    if args.measure_frequency:measure_frequency(args)
    else:report(args)
