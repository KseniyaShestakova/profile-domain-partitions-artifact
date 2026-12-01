"""Validate paired progressive measurements and compare preserved PG/FJ results."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics as st

ROOT=Path(__file__).resolve().parents[2]


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def quantile(values,p):
    data=sorted(values)
    if not data: return None
    pos=(len(data)-1)*p;i=int(pos);j=min(i+1,len(data)-1)
    return data[i]+(data[j]-data[i])*(pos-i)
def gmean(values): return math.exp(st.mean(math.log(x) for x in values)) if values else None
def successful(row):
    runs=row.get('end_to_end',[])
    return bool(runs) and all(r['status']=='ok' for r in runs)
def timing(row,field): return st.median(e[field] for e in row['end_to_end'])
def metrics(record):
    good=[r for r in record['rows'] if r.get('estimate') is not None and r.get('error') is None]
    e2e=[r for r in good if successful(r)]
    result=dict(ce_coverage=len(good),e2e_coverage=len(e2e),
        ce_median_ms=1000*st.median(r['estimation_seconds'] for r in good) if good else None,
        ce_mean_ms=1000*st.mean(r['estimation_seconds'] for r in good) if good else None,
        ce_p95_ms=quantile([1000*r['estimation_seconds'] for r in good],.95),
        q50=quantile([r['qerror'] for r in good],.5),q95=quantile([r['qerror'] for r in good],.95),
        q99=quantile([r['qerror'] for r in good],.99))
    for field,name in [('planning_and_estimation_seconds','plan'),('execution_seconds','exec'),('total_seconds','e2e')]:
        values=[1000*timing(r,field) for r in e2e]
        result[name+'_mean_ms']=st.mean(values) if values else None
        result[name+'_median_ms']=st.median(values) if values else None
    values=[1000*r['all_subplan_estimation_seconds'] for r in good if 'all_subplan_estimation_seconds' in r]
    if values:
        result['all_subplan_median_ms']=st.median(values)
        result['all_subplan_mean_ms']=st.mean(values)
        result['all_subplan_p95_ms']=quantile(values,.95)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    args=parser.parse_args();root=args.input.resolve()
    protected=json.loads((root/'preserved_sources.json').read_text())
    preservation={path:digest(Path(path))==expected for path,expected in protected.items()}
    assert all(preservation.values()),preservation
    jobs=json.loads((root/'jobs.json').read_text())
    assert all(j['exit_code']==0 for j in jobs),jobs
    reports={};pairs=[];checks=[];evidence=[]
    for job in jobs:
        ds=job['dataset']
        independent_path=root/ds/'independent.json';progressive_path=root/ds/'progressive.json'
        a=json.loads(independent_path.read_text());b=json.loads(progressive_path.read_text())
        old=json.loads(Path(a['reference_source']).read_text())
        pgpath=ROOT/'full_scale_benchmark/results/postgres_native_fixed_20261125'/ds/'postgres/result.json'
        pg=json.loads(pgpath.read_text())
        assert a['status']==b['status']=='complete',(ds,a['status'],b['status'])
        assert a['metrics']['model_sha256']==b['metrics']['model_sha256']
        assert digest(Path(b['metrics']['model_path']))==b['metrics']['model_sha256'],'Trained model changed'
        assert len(a['rows'])==len(b['rows'])==len(old['rows'])==len(pg['rows'])
        assert a['workload_sha256']==b['workload_sha256']==pg['workload_sha256']
        rowpairs=[];subplans=0;reuse=dict(bn_computations=0,bn_reuses=0,elimination_computations=0,elimination_reuses=0)
        for ar,br,hr,pr in zip(a['rows'],b['rows'],old['rows'],pg['rows']):
            assert ar['index']==br['index']==hr['index']==pr['index']
            assert ar['sql']==br['sql']==hr['sql']==pr['sql']
            assert ar['truth']==br['truth']==hr['truth']==pr['truth']
            assert ar['error'] is None and br['error'] is None
            assert ar['historical_estimate_matches'] and br['historical_estimate_matches'],(ds,ar['index'],'historical prediction changed')
            assert math.isclose(ar['estimate'],br['estimate'],rel_tol=1e-12,abs_tol=1e-8)
            assert math.isclose(br['progressive_full_estimate'],br['estimate'],rel_tol=1e-12,abs_tol=1e-8), (ds,br['index'],'Batch/standalone root mismatch')
            audit=br['subplan_audit'];subplans+=audit['subplans']
            assert audit['all_subplan_estimates_match']
            assert audit['independent'].keys()==audit['progressive'].keys()
            for mask,value in audit['independent'].items():
                assert math.isclose(value,audit['progressive'][mask],rel_tol=1e-12,abs_tol=1e-8)
            for k in reuse: reuse[k]+=audit['reuse'][k]
            assert len(ar['estimation_timings'])==len(br['estimation_timings'])==3
            assert len(ar['all_subplan_estimation_timings'])==len(br['all_subplan_estimation_timings'])==3
            for row in (ar,br):
                assert len(row['end_to_end'])==3 and successful(row)
            for ae,be in zip(ar['end_to_end'],br['end_to_end']):
                assert ae['order']==be['order'],(ds,ar['index'],'join order changed')
                assert ae['physical_order_verified'] is not False and be['physical_order_verified'] is not False
                assert ae['estimator_calls']==be['estimator_calls']==audit['subplans']
                for mask,value in audit['independent'].items():
                    assert math.isclose(value,be['progressive_estimation']['estimates'][mask],rel_tol=1e-12,abs_tol=1e-8)
            data=dict(dataset=ds,index=ar['index'],
                independent_ce_ms=1000*ar['estimation_seconds'],
                progressive_ce_ms=1000*br['estimation_seconds'],
                historical_factorjoin_ce_ms=1000*hr['estimation_seconds'],
                historical_postgres_ce_ms=1000*pr['estimation_seconds'],
                independent_batch_ms=1000*ar['all_subplan_estimation_seconds'],
                progressive_batch_ms=1000*br['all_subplan_estimation_seconds'],
                independent_plan_ms=1000*timing(ar,'planning_and_estimation_seconds'),
                progressive_plan_ms=1000*timing(br,'planning_and_estimation_seconds'),
                independent_execution_ms=1000*timing(ar,'execution_seconds'),
                progressive_execution_ms=1000*timing(br,'execution_seconds'),
                independent_e2e_ms=1000*timing(ar,'total_seconds'),
                progressive_e2e_ms=1000*timing(br,'total_seconds'),
                historical_factorjoin_e2e_ms=1000*timing(hr,'total_seconds') if successful(hr) else None,
                historical_postgres_e2e_ms=1000*timing(pr,'total_seconds') if successful(pr) else None,
                batch_speedup=ar['all_subplan_estimation_seconds']/br['all_subplan_estimation_seconds'],
                plan_speedup=timing(ar,'planning_and_estimation_seconds')/timing(br,'planning_and_estimation_seconds'),
                e2e_speedup=timing(ar,'total_seconds')/timing(br,'total_seconds'),
                subplans=audit['subplans'],qerror=br['qerror'],
                historical_factorjoin_qerror=hr['qerror'],historical_postgres_qerror=pr['qerror'])
            rowpairs.append(data);pairs.append(data)
        reports[ds]=dict(queries=len(b['rows']),audited_subplans=subplans,reuse=reuse,
            independent=metrics(a),progressive=metrics(b),historical_factorjoin=metrics(old),historical_postgres=metrics(pg),
            paired_batch_speedup_gmean=gmean([r['batch_speedup'] for r in rowpairs]),
            paired_plan_speedup_gmean=gmean([r['plan_speedup'] for r in rowpairs]),
            paired_e2e_speedup_gmean=gmean([r['e2e_speedup'] for r in rowpairs]),
            all_historical_estimates_unchanged=True,all_subplan_estimates_unchanged=True,all_join_orders_unchanged=True)
        for name in ('historical_factorjoin','independent','progressive'):
            reports[ds][name+'_e2e_gap_vs_historical_pg_pct']=100*(reports[ds][name]['e2e_mean_ms']/reports[ds]['historical_postgres']['e2e_mean_ms']-1)
        for path in (independent_path,progressive_path,Path(a['reference_source']),pgpath):
            evidence.append(dict(path=str(path),sha256=digest(path)))
        checks.append(dict(dataset=ds,queries=len(b['rows']),audited_subplans=subplans,passed=True))
    report=dict(datasets=reports,validation=checks,evidence=evidence,preservation=preservation,
        report_script_sha256=digest(Path(__file__)),
        caveats=['Shared optimizer/DuckDB E2E, not native PostgreSQL execution',
                 'Fresh independent/progressive runs interleaved; preserved PostgreSQL and old FactorJoin are historical cohorts',
                 '2D progressive reuse adapter, not the incompatible legacy get_cardinality_bound_all implementation',
                 'Full-query standalone CE and all-subplan batch latency are separate metrics',
                 'Same trained models; historical build costs attributed, no retraining',
                 'One campaign with three repetitions; no claim of statistical significance across independent campaigns'])
    (root/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    with (root/'per_query_comparison.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(pairs[0]));writer.writeheader();writer.writerows(pairs)
    text=['FactorJoin query-local progressive 2D inference — paired rerun',
          '', 'Validation: historical result files preserved; full-query and every connected-subplan prediction match independent inference; join orders unchanged.',
          '', 'Times below are milliseconds. E2E and Plan+CE are means of per-query median repetitions.',
          'Full-query CE and all-subplan batch times are medians across queries.', '',
          'Dataset | n | Historical FJ E2E | Historical PG E2E | Fresh independent E2E | Progressive E2E | Fresh independent Plan+CE | Progressive Plan+CE']
    for ds,r in reports.items():
        a,b,h,p=(r[k] for k in ('independent','progressive','historical_factorjoin','historical_postgres'))
        text.append(f"{ds} | {r['queries']} | {h['e2e_mean_ms']:.3f} | {p['e2e_mean_ms']:.3f} | {a['e2e_mean_ms']:.3f} | {b['e2e_mean_ms']:.3f} | {a['plan_mean_ms']:.3f} | {b['plan_mean_ms']:.3f}")
    text+=['','Dataset | Historical FJ median E2E | Historical PG median E2E | Fresh independent median E2E | Progressive median E2E']
    for ds,r in reports.items():
        a,b,h,p=(r[k] for k in ('independent','progressive','historical_factorjoin','historical_postgres'))
        text.append(f"{ds} | {h['e2e_median_ms']:.3f} | {p['e2e_median_ms']:.3f} | {a['e2e_median_ms']:.3f} | {b['e2e_median_ms']:.3f}")
    text+=['','Dataset | Independent batch | Progressive batch | Paired batch speedup (gmean) | Paired Plan+CE speedup (gmean) | Paired E2E speedup (gmean)']
    for ds,r in reports.items():
        a,b=r['independent'],r['progressive']
        text.append(f"{ds} | {a['all_subplan_median_ms']:.3f} | {b['all_subplan_median_ms']:.3f} | {r['paired_batch_speedup_gmean']:.3f}x | {r['paired_plan_speedup_gmean']:.3f}x | {r['paired_e2e_speedup_gmean']:.3f}x")
    text+=['','Dataset | Historical FJ mean E2E gap vs preserved PG (%) | Fresh independent gap (%) | Progressive gap (%)',
           'Positive values mean FactorJoin is slower; historical PG comparisons include cohort effects.']
    for ds,r in reports.items():
        text.append(f"{ds} | {r['historical_factorjoin_e2e_gap_vs_historical_pg_pct']:+.2f} | {r['independent_e2e_gap_vs_historical_pg_pct']:+.2f} | {r['progressive_e2e_gap_vs_historical_pg_pct']:+.2f}")
    text+=['','Dataset | Independent standalone CE | Progressive standalone CE | Historical q50/q95 | New q50/q95 | Audited-pass BN reuses | Audited-pass intermediate-factor reuses']
    for ds,r in reports.items():
        a,b,h=(r[k] for k in ('independent','progressive','historical_factorjoin'))
        text.append(f"{ds} | {a['ce_median_ms']:.3f} | {b['ce_median_ms']:.3f} | {h['q50']:.6g}/{h['q95']:.6g} | {b['q50']:.6g}/{b['q95']:.6g} | {r['reuse']['bn_reuses']} | {r['reuse']['elimination_reuses']}")
    text+=['','Interpretation: progressive reuse changes planning cost, not cardinality predictions or selected join orders. Any execution-time differences between fresh modes are measurement variation, since their chosen orders match.',
           'Use paired fresh independent/progressive ratios to isolate the inference change. Historical PG/FJ gaps also include cohort effects.',
           '', 'Limits:']+report['caveats']
    (root/'comparison.txt').write_text('\n'.join(text)+'\n')
    (root/'validation.json').write_text(json.dumps(dict(passed=True,checks=checks,preservation=preservation),indent=2)+'\n')
    print('\n'.join(text))


if __name__=='__main__': main()
