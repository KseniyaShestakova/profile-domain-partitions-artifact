"""Recompute supplemental CE, resource, E2E, and paired CC speed-up tables."""
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT/'full_scale_benchmark/server_native_duckdb'))
from protocol import save, sha
from reporting import phase_median, timing_rows, censored, POLICY


def quantile(values, p):
    if not values:
        return None
    v = sorted(values); at = (len(v)-1)*p; i = int(at)
    return v[i] + (v[min(i+1, len(v)-1)]-v[i])*(at-i)


def distribution(v):
    return dict(coverage=len(v), mean=statistics.mean(v) if v else None,
                median=quantile(v, .5), p95=quantile(v, .95), p99=quantile(v, .99),
                sum=sum(v) if v else None)


def speedups(pairs):
    if not pairs:
        return None
    ratios = [b/a for a, b in pairs]
    return dict(pairs=len(pairs), geomean=math.exp(statistics.mean(map(math.log, ratios))),
                median=statistics.median(ratios), p95=quantile(ratios, .95),
                workload=sum(b for a,b in pairs)/sum(a for a,b in pairs))


def plan_hash(nodes):
    def shape(nodes):
        return [dict(name=n.get('name',n.get('operator_name','')).strip(),
                     extra_info={k:v for k,v in n.get('extra_info',{}).items() if k!='Estimated Cardinality'},
                     children=shape(n.get('children',[]))) for n in nodes]
    return hashlib.sha256(json.dumps(shape(nodes),sort_keys=True,separators=(',',':')).encode()).hexdigest()


def report(output):
    output = Path(output)
    reference = json.loads((HERE/'cc_reference.json').read_text())
    rows = []
    for status_file in sorted(output.glob('*/status.json')):
        status = json.loads(status_file.read_text())
        if not status.get('result'):
            continue
        path = output/status['result']
        if sha(path) != status['result_sha256']:
            raise ValueError('Completed result changed: '+str(path))
        d = json.loads(path.read_text()); ds = d['dataset']
        ce = [r for r in d['rows'] if not r.get('ce_error') and r.get('estimate') is not None]
        q = [max(r['estimate'], 1)/max(r['truth'], 1) for r in ce]
        q = [max(x, 1/x) for x in q]
        item = dict(dataset=ds, method=d['method'], status=d['status'],
            budget_ms=d['configuration']['wanderjoin_budget_ms'], queries=len(d['rows']),
            total_queries=d['total_query_count'], ce_ms=distribution([1000*r['estimation_seconds'] for r in ce]),
            qerror=dict(distribution(q), geomean=math.exp(statistics.mean(map(math.log, q))) if q else None),
            preprocessing_seconds=d['metrics'].get('preprocessing_seconds'),
            state_mib=d['metrics']['serialized_state_bytes']/2**20,
            state_size_kind=d['metrics']['state_size_kind'], result=str(path.relative_to(output)),
            result_sha256=sha(path), censored_queries=sum(censored(r) for r in timing_rows(d).values()),
            cc_reference=reference['sources'][ds])
        timed = timing_rows(d)
        plan_pairs = []
        for index,r in timed.items():
            successful=[s for s in r['end_to_end'] if s.get('status')=='ok' and s.get('physical_plan')]
            if len(successful)!=3:
                continue
            hashes={plan_hash(s['physical_plan']) for s in successful}
            representative=sorted(successful,key=lambda s:s['execution_seconds'])[1]
            digest=plan_hash(representative['physical_plan'])
            ref=reference['datasets'][ds][str(index)]
            assert (r['sql'],r['truth'])==(ref['sql'],ref['truth'])
            plan_pairs.append(dict(index=index,cc_match=digest==ref['cc_plan'],
                                   truecard_match=digest==ref['truecard_plan'],
                                   distinct_repetition_plans=len(hashes)))
        item['plan_agreement']=dict(available_queries=len(plan_pairs),
            matches_cc=sum(p['cc_match'] for p in plan_pairs),
            matches_truecard=sum(p['truecard_match'] for p in plan_pairs),
            varying_repetition_plans=sum(p['distinct_repetition_plans']>1 for p in plan_pairs),
            representative='Median-execution-time repetition; all three repetitions must succeed; cardinality annotations ignored',
            queries=plan_pairs)
        for field, label in [('total_seconds','e2e'),('execution_seconds','execution'),
                             ('estimation_and_bridge_seconds','all_subplan_ce'),
                             ('native_planning_seconds','planning')]:
            item[label+'_ms'] = distribution([1000*value for r in timed.values()
                if (value := phase_median(r, field)) is not None])
            if label in ('e2e','execution'):
                pairs = []
                for index, r in timed.items():
                    ref = reference['datasets'][ds][str(index)]
                    assert (r['sql'],r['truth']) == (ref['sql'],ref['truth'])
                    pairs.append((ref[field], phase_median(r,field)))
                item[label+'_cc_speedup'] = speedups(pairs)
                changed={p['index'] for p in plan_pairs if not p['cc_match']}
                item[label+'_cc_speedup_different_plans']=speedups([
                    (reference['datasets'][ds][str(index)][field],phase_median(r,field))
                    for index,r in timed.items() if index in changed])
        rows.append(item)
    result = dict(rows=rows, timeout_policy=POLICY,
        definitions='CE: arithmetic mean latency and geometric mean q-error of full-query estimates, '
        'after median-of-three per query. E2E: fresh all-connected-subplan CE + transfer + DuckDB prepare + execution. '
        'CC ratios use the saved original EC2 campaign, a separate timing cohort. '
        'Partial coverage is explicit; no-estimate failures are not imputed.')
    save(output/'summary.json', result)
    fields = ['dataset','method','budget_ms','status','queries','total_queries','ce_queries',
              'mean_ce_ms','geomean_qerror','preprocessing_seconds','state_mib',
              'timing_queries','censored_queries','mean_e2e_ms','mean_execution_ms']
    with (output/'summary.csv').open('w') as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for r in rows:
            w.writerow({k:r.get(k) for k in fields[:6]+['preprocessing_seconds','state_mib','censored_queries']} |
                dict(ce_queries=r['ce_ms']['coverage'],mean_ce_ms=r['ce_ms']['mean'],
                     geomean_qerror=r['qerror']['geomean'],timing_queries=r['e2e_ms']['coverage'],
                     mean_e2e_ms=r['e2e_ms']['mean'],mean_execution_ms=r['execution_ms']['mean']))
    lines = ['# Supplemental WanderJoin budgets', '', POLICY, '',
             '| Dataset | Budget (ms) | CE coverage | E2E coverage | CE mean (ms) | GM q-error | E2E mean (ms) | Execution mean (ms) | State (MiB) |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        def fmt(v): return 'n/a' if v is None else '%.4g' % v
        lines.append('| %s | %s | %s/%s | %s/%s | %s | %s | %s | %s | %s |' % (
            r['dataset'],r['budget_ms'],r['ce_ms']['coverage'],r['total_queries'],
            r['e2e_ms']['coverage'],r['total_queries'],fmt(r['ce_ms']['mean']),fmt(r['qerror']['geomean']),
            fmt(r['e2e_ms']['mean']),fmt(r['execution_ms']['mean']),fmt(r['state_mib'])))
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    return result


if __name__ == '__main__':
    report(sys.argv[1])
