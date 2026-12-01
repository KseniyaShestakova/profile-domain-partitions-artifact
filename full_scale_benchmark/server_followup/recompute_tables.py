"""Recompute Tables 2/3/24-style statistics from saved server result JSONs.

Supply only the latest authoritative result for each dataset/method. Original
timeout attempts remain evidence, but must not also be passed as another method.
No estimator, query execution, or third-party package is required.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'full_scale_benchmark/server_native_duckdb'))
from reporting import phase_median, timing_rows, censored, POLICY


def quantile(values, probability):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def distribution(values):
    return dict(mean=statistics.mean(values) if values else None,
                p50=quantile(values, .5), p95=quantile(values, .95),
                p99=quantile(values, .99))


def successful(row):
    return (len(row.get('warmups', [])) == 1 and
            len(row.get('end_to_end', [])) == 3 and
            all(s['status'] == 'ok' for s in row['warmups'] + row['end_to_end']))


def summarize(paths):
    records, sources, table2, table3, table24, ratios = {}, [], [], [], [], []
    for path in paths:
        raw = path.read_bytes()
        record = json.loads(raw)
        if record['status'] not in ('complete', 'complete_with_query_failures'):
            raise ValueError('Result has not finished: ' + str(path))
        key = record['dataset'], record['method']
        if key in records:
            raise ValueError('Multiple attempts supplied for %s; choose the authoritative result' % (key,))
        records[key] = record
        identity = dict(dataset=key[0], method=key[1])
        sources.append(dict(identity, path=str(path.resolve()), sha256=hashlib.sha256(raw).hexdigest(),
            configuration=record['configuration'], timeout_retry=record.get('timeout_retry'),
            timing_scope=record.get('timing_scope')))
        metrics = record['metrics']
        state = metrics.get('serialized_state_bytes')
        table2.append(dict(identity, preprocessing_seconds=metrics.get('preprocessing_seconds'),
            state_mib=state/(1024**2) if state is not None else None,
            state_size_kind=metrics.get('state_size_kind'),
            construction_and_load_seconds=record.get('model_construction_and_load_seconds')))
        ce = [r for r in record['rows'] if not r.get('ce_error') and r.get('estimate') is not None]
        errors = [max(max(r['estimate'], 1)/max(r['truth'], 1),
                      max(r['truth'], 1)/max(r['estimate'], 1)) for r in ce]
        table3.append(dict(identity, coverage=len(ce), total_queries=len(record['rows']),
            ce_ms=distribution([r['estimation_seconds']*1000 for r in ce]),
            qerror=distribution(errors)))
        good = [r for r in record['rows'] if successful(r)]
        timed=timing_rows(record)
        phases = {}
        for label, field in [('plan_ce_ms', 'planning_and_estimation_seconds'),
                             ('execution_ms', 'execution_seconds'), ('e2e_ms', 'total_seconds'),
                             ('all_subplan_ce_ms', 'estimation_and_bridge_seconds'),
                             ('native_planning_ms', 'native_planning_seconds')]:
            phases[label] = distribution([value*1000 for r in timed.values()
                if (value := phase_median(r,field)) is not None])
            phases[label]['coverage']=sum(phase_median(r,field) is not None for r in timed.values())
        table24.append(dict(identity, coverage=len(good), total_queries=len(record['rows']),
            timing_coverage=len(timed),censored_query_indices=[r['index'] for r in timed.values() if censored(r)],
            excluded_query_indices=[r['index'] for r in record['rows'] if r['index'] not in timed], **phases))
    for (dataset, method), record in records.items():
        baseline = records.get((dataset, 'conditional'))
        if not baseline:
            continue
        left = timing_rows(baseline)
        right = timing_rows(record)
        pair_values, left_times, right_times = [], [], []
        for index in sorted(left.keys() & right.keys()):
            a, b = left[index], right[index]
            if (a['sql'], a['truth']) != (b['sql'], b['truth']):
                raise ValueError('Paired SQL/truth differs')
            x = phase_median(a,'total_seconds')
            y = phase_median(b,'total_seconds')
            left_times.append(x)
            right_times.append(y)
            pair_values.append(y/x)
        ratios.append(dict(dataset=dataset, method=method, pairs=len(pair_values),
            geometric_mean=math.exp(statistics.mean(math.log(x) for x in pair_values)) if pair_values else None,
            p50=quantile(pair_values,.5), p95=quantile(pair_values,.95), p99=quantile(pair_values,.99),
            workload_total_ratio=sum(right_times)/sum(left_times) if left_times else None))
    return dict(sources=sources, table2=table2, table3=table3, table24=table24,
        paired_e2e_over_cc=ratios,
        conventions=POLICY+' Linear-interpolated quantiles; matching SQL/truth pairs. New native-optimizer server cohort, not the historical forced-left-deep cohort.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--result', type=Path, action='append')
    parser.add_argument('--run-dir', type=Path, help='Select the authoritative finished results from job status files')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if bool(args.result) == bool(args.run_dir):
        parser.error('Supply either --result files or --run-dir')
    paths = args.result or []
    if args.run_dir:
        for status in sorted(args.run_dir.glob('*/status.json')):
            state = json.loads(status.read_text())
            if state['status'] not in ('complete','complete_with_query_failures'):
                continue
            path = args.run_dir / state['result']
            if hashlib.sha256(path.read_bytes()).hexdigest() != state['result_sha256']:
                raise ValueError('Authoritative result changed: ' + str(path))
            paths.append(path)
    output = summarize(paths)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output,indent=2,allow_nan=False)+'\n')
    print(args.output)
