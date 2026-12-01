"""Serial native-optimizer rerun on STATS-CEB, Financial and full JOB-light."""
import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import traceback
import math

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'full_scale_benchmark'
sys.path[:0] = [str(HERE), str(HERE / 'reproduction')]
METHODS = ['conditional', 'serial_voptimal', 'factorjoin', 'tkhist', 'bayescard', 'duckdb',
           'postgres', 'deepdb', 'deepdb_relationship', 'price', 'wanderjoin', 'lpbound',
           'block', 'workload_block']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')
    temp.replace(path)


def cpp(method, dataset, source):
    import native_api as native
    from interleave_conditional_counts import Session
    from repro_paths import inference_state_path
    if method == 'serial_voptimal':
        source = HERE / f'results/serial_voptimal_baseline_20261124/{dataset}/ours/result.json'
    state = inference_state_path(source, packed=method in ('conditional', 'serial_voptimal'))
    native.lib.ce_session_open.argtypes = [C.c_char_p, C.POINTER(C.c_void_p)]
    native.lib.ce_session_estimate.argtypes = [C.c_void_p, C.c_char_p, C.POINTER(C.c_double), C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes = [C.c_void_p]
    native.lib.ce_session_close.restype = None
    estimator = Session(state)
    estimator.metrics = dict(json.loads(source.read_text())['metrics'], source_result=str(source),
                             source_result_sha256=sha(source), inference_state=str(state),
                             inference_state_sha256=sha(state),
                             preprocessing_attribution='Historical saved synopsis; fresh online inference')
    return estimator


def worker(args):
    import run_one
    from native_duckdb.saved_estimators import load
    selections = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    meta = selections[args.dataset]['sources'].get(args.method, {})
    source = Path(meta['source']) if meta.get('source') else None
    if source and sha(source) != meta['sha256']:
        raise ValueError(('Changed historical source', source))
    def factory(tables, domains, training, directory, config):
        if args.method in ('conditional', 'block', 'workload_block', 'serial_voptimal'):
            return cpp(args.method, args.dataset, source)
        return load(args.method, tables, domains, training, directory, dict(config, dataset=args.dataset))
    run_one.adapter = lambda method: factory
    settings = argparse.Namespace(dataset=args.dataset, method=args.method, output=str(args.output),
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=args.query_timeout,
        limit=args.limit, skip_execution=False, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000, exit_after_final_save=True)
    settings.resume_result=str(args.resume_result) if getattr(args,'resume_result',None) else None
    raise SystemExit(run_one.run(settings))


def report(output):
    manifest = json.loads((output / 'campaign.json').read_text())
    rows = []
    def structure(plan):
        return [(node['name'].strip(), node.get('extra_info', {}).get('Table'),
                 structure(node.get('children', []))) for node in plan]
    for job in manifest['jobs']:
        path = Path(job['result'])
        if not path.exists():
            rows.append(dict(dataset=job['dataset'], method=job['method'], status=job['status'], ce=0, e2e=0))
            continue
        data = json.loads(path.read_text())
        good = [r for r in data['rows'] if r.get('estimate') is not None]
        required = data['configuration'].get('execution_repeats', 3)
        complete = [r for r in good if len(r.get('end_to_end', [])) == required and all(e['status'] == 'ok' for e in r['end_to_end'])]
        row = dict(dataset=job['dataset'], method=job['method'], status=data['status'],
                   total=data['total_query_count'], ce=len(good), e2e=len(complete), result=str(path),
                   result_sha256=sha(path), historical_reference=job.get('historical_reference'))
        if good:
            row['q50'] = statistics.median(r['qerror'] for r in good)
        if complete:
            for key, label in [('planning_and_estimation_seconds', 'planning_mean_ms'),
                               ('execution_seconds', 'execution_mean_ms'), ('total_seconds', 'e2e_mean_ms')]:
                row[label] = 1000 * statistics.mean(statistics.median(e[key] for e in r['end_to_end']) for r in complete)
            row['e2e_median_ms'] = 1000 * statistics.median(statistics.median(e['total_seconds'] for e in r['end_to_end']) for r in complete)
            row['verified_operators'] = sum(len(e.get('physical_estimates_verified', [])) for r in complete for e in r['end_to_end'])
        row['failures'] = [dict(index=r['index'], error=e.get('error')) for r in data['rows']
                           for e in r.get('end_to_end', []) if e['status'] != 'ok']
        row['ce_failures'] = [dict(index=r['index'], error=r.get('error')) for r in data['rows']
                              if r.get('estimate') is None]
        row['execution_timeout_indices'] = sorted({f['index'] for f in row['failures']
            if 'Interrupted!' in (f.get('error') or '') or 'Query interrupted' in (f.get('error') or '')})
        row['query_timeout_seconds'] = data.get('configuration', {}).get('query_timeout', 60)
        reference = job.get('historical_reference')
        if reference and Path(reference).exists():
            historical = json.loads(Path(reference).read_text())
            old = {r['index']: r for r in historical['rows']}
            pairs = []
            for r in complete:
                prior = old.get(r['index'])
                if prior is None or (prior['sql'], prior['truth']) != (r['sql'], r['truth']):
                    raise AssertionError(('Historical workload identity mismatch', job['dataset'], job['method'], r['index']))
                samples = prior.get('end_to_end', [])
                count = historical.get('configuration', {}).get('execution_repeats', 3)
                if len(samples) != count or any(e['status'] != 'ok' for e in samples):
                    continue
                before = statistics.median(e['total_seconds'] for e in samples)
                after = statistics.median(e['total_seconds'] for e in r['end_to_end'])
                pairs.append(dict(index=r['index'], historical_seconds=before, native_seconds=after,
                                  historical_over_native=before / after,
                                  physical_structure_changed=structure(samples[0].get('physical_plan', [])) !=
                                      structure(r['end_to_end'][0].get('physical_plan', []))))
            row['historical_comparison'] = dict(pairs=pairs, count=len(pairs),
                historical_reference_sha256=sha(reference),
                scope='Descriptive comparison of different protocols/cohorts; identical successful SQL/truth instances only')
            if pairs:
                row['historical_comparison']['geometric_mean_ratio'] = math.exp(statistics.mean(math.log(p['historical_over_native']) for p in pairs))
                row['historical_comparison']['changed_physical_structures'] = sum(p['physical_structure_changed'] for p in pairs)
        rows.append(row)
    cc = {r['dataset']: json.loads(Path(r['result']).read_text()) for r in rows
          if r['method'] == 'conditional' and r.get('result')}
    def successful(record):
        repeats = record.get('configuration', {}).get('execution_repeats', 3)
        return {r['index']: r for r in record['rows'] if len(r.get('end_to_end', [])) == repeats
                and all(e['status'] == 'ok' for e in r['end_to_end'])}
    for entry in rows:
        if entry['dataset'] not in cc or not entry.get('result'):
            continue
        baseline = successful(cc[entry['dataset']])
        other = successful(json.loads(Path(entry['result']).read_text()))
        pairs = []
        for index in sorted(baseline.keys() & other.keys()):
            a, b = baseline[index], other[index]
            if (a['sql'], a['truth']) != (b['sql'], b['truth']):
                raise AssertionError(('Native CC workload mismatch', entry['method'], index))
            numerator = statistics.median(e['total_seconds'] for e in b['end_to_end'])
            denominator = statistics.median(e['total_seconds'] for e in a['end_to_end'])
            pairs.append(dict(index=index, comparator_over_cc=numerator / denominator,
                physical_structure_changed=structure(a['end_to_end'][0]['physical_plan']) !=
                    structure(b['end_to_end'][0]['physical_plan'])))
        if pairs:
            entry['native_cc_comparison'] = dict(count=len(pairs), pairs=pairs,
                geometric_mean_ratio=math.exp(statistics.mean(math.log(p['comparator_over_cc']) for p in pairs)),
                median_ratio=statistics.median(p['comparator_over_cc'] for p in pairs),
                changed_physical_structures=sum(p['physical_structure_changed'] for p in pairs),
                scope='Identical successful SQL/truth instances under the native protocol; serial method cohorts')
    save(output / 'summary.json', rows)
    text = ['# Native DuckDB E2E rerun', '',
        'STATS-CEB (146 queries), Financial (106), and full IMDb/JOB-light (70). '
        'Fresh connected-subquery estimation, estimate installation, native optimization and '
        'prepared physical execution; all native optimizer passes enabled. Three repetitions, '
        'per-query medians. Synopses are reloaded with historical construction costs attributed. '
        'Every successful result is checked against truth; injected physical estimates and '
        'native-search consumption are audited. Historical evidence is linked and never overwritten. '
        'Historical forced-order measurements are a separate protocol and timing cohort. '
        'Absolute timing means use only queries with all required successful repetitions; '
        'failed and timed-out attempts are retained in the raw results and excluded from those means. '
        'Compare partial coverage through matched query sets, not unmatched absolute means.', '',
        '| Dataset | Method | CE | E2E | Plan+CE mean ms | Execution mean ms | E2E mean ms |',
        '|---|---|---:|---:|---:|---:|---:|']
    for row in rows:
        f = lambda key: f'{row[key]:.3f}' if key in row else '—'
        n = row.get('total', {'stats':146,'financial':106,'imdb_full':70}[row['dataset']])
        text.append(f"| {row['dataset']} | {row['method']} | {row['ce']}/{n} | {row['e2e']}/{n} | "
                    f"{f('planning_mean_ms')} | {f('execution_mean_ms')} | {f('e2e_mean_ms')} |")
    text += ['', '| Dataset | Method | Matched native queries | Comparator/CC E2E geometric mean | Different physical trees |',
             '|---|---|---:|---:|---:|']
    for row in rows:
        comparison = row.get('native_cc_comparison', {})
        if comparison.get('count'):
            text.append(f"| {row['dataset']} | {row['method']} | {comparison['count']} | {comparison['geometric_mean_ratio']:.3f} | {comparison['changed_physical_structures']} |")
    text += ['', 'Ordered physical trees include build/probe orientation and omit cardinality labels. '
             'Tree comparisons use the first recorded repetition; every repetition plan is retained. '
             'Timings use all required repetitions through per-query medians.', '',
             '| Dataset | Method | Matched queries | Historical/native E2E geometric mean |',
             '|---|---|---:|---:|']
    for row in rows:
        comparison = row.get('historical_comparison', {})
        if comparison.get('count'):
            text.append(f"| {row['dataset']} | {row['method']} | {comparison['count']} | {comparison['geometric_mean_ratio']:.3f} |")
    text += ['', 'Ratios above are descriptive: the historical protocol forced a left-deep order '
             'in a different measurement cohort. They do not isolate the causal effect of native '
             'injection. Named FactorJoin variants remain separate: original 200-bin BN, STATS '
             '100-bin BN with query-local 2D reuse, and JOB-light 1% fixed-sample/100-requested-bin '
             '1D inference (39 actual title.id bins on full IMDb, versus released default 800). '
             'The JOB-light sampling routine’s original NaN on query index 16 remains a failure.', '',
             'FLAT and SumRDF have no faithful complete selected baseline in the current '
             'comparison; they remain explicitly unavailable rather than receiving substituted '
             'predictions. DeepDB Python is a separate JOB-light row only. Partial E2E coverage '
             'must not be ranked against full coverage without matching query sets.', '']
    (output / 'report.md').write_text('\n'.join(text))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--library', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--datasets', nargs='+', default=['stats', 'financial', 'imdb_full'])
    p.add_argument('--methods', nargs='+', default=METHODS)
    p.add_argument('--worker', action='store_true')
    p.add_argument('--resume-result', type=Path)
    p.add_argument('--dataset')
    p.add_argument('--method')
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--execution-repeats', type=int, default=3)
    p.add_argument('--query-timeout', type=float, default=60)
    p.add_argument('--after-campaign', type=Path, nargs='*', default=[])
    p.add_argument('--import-job-cohorts', type=Path, nargs='*', default=[])
    p.add_argument('--report-only', action='store_true')
    p.add_argument('--no-extra-configurations', action='store_true', help='Run exactly the requested methods')
    a = p.parse_args()
    a.library, a.output = a.library.resolve(), a.output.resolve()
    os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'] = str(a.library)
    if a.worker:
        worker(a)
    if a.report_only:
        report(a.output)
        return
    for path in a.after_campaign:
        while True:
            try:
                document = json.loads(path.read_text())
                if document.get('status') != 'running':
                    break
            except (FileNotFoundError, json.JSONDecodeError):
                pass
            time.sleep(5)
    a.output.mkdir(parents=True, exist_ok=False)
    selected = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    manifest = dict(status='running', protocol='native_duckdb_injection', library=str(a.library),
                    library_sha256=sha(a.library), execution_repeats=a.execution_repeats,
                    unavailable_methods=['flat', 'sumrdf'], jobs=[])
    imported = {}
    for cohort in a.import_job_cohorts:
        doc = json.loads((cohort / 'jobs.json').read_text())
        for job in doc['jobs']:
            files = list((cohort / job['method']).glob('imdb_full/*/result.json'))
            if files:
                imported[job['method']] = files[0].resolve()
    def checkpoint():
        save(a.output / 'campaign.json', manifest)
        report(a.output)
    checkpoint()
    for dataset in a.datasets:
        methods = list(a.methods)
        if dataset == 'imdb_full' and not a.no_extra_configurations:
            methods += ['deepdb_python', 'factorjoin_job_sampling']
        if dataset == 'stats' and not a.no_extra_configurations:
            methods.append('factorjoin_stats100')
        for method in dict.fromkeys(methods):
            reference = selected[dataset]['sources'].get('deepdb_interpreted' if method == 'deepdb_python' else method, {}).get('source')
            if method == 'serial_voptimal':
                reference = str(HERE / f'results/serial_voptimal_baseline_20261124/{dataset}/ours/result.json')
            if method == 'postgres':
                reference = str(HERE / f'results/postgres_native_fixed_20261125/{dataset}/postgres/result.json')
            if method == 'tkhist':
                reference = str(HERE / f'results/tkhist_authorpaths_20261123/{dataset}/tkhist/result.json')
            if method == 'factorjoin_stats100':
                reference = str(HERE / 'results/factorjoin_paper_pipeline_20261125/stats/result.json')
            if method == 'factorjoin_job_sampling':
                reference = str(HERE / 'results/factorjoin_paper_pipeline_native_20261125/imdb_full/result.json')
            if dataset == 'imdb_full' and method in imported:
                result = imported[method]
                manifest['jobs'].append(dict(dataset=dataset, method=method, status='imported',
                    result=str(result), result_sha256=sha(result), historical_reference=reference))
                checkpoint()
                continue
            result = a.output / dataset / method / 'result.json'
            command = [sys.executable, str(Path(__file__).resolve()), '--worker', '--dataset', dataset,
                '--method', method, '--library', str(a.library), '--output', str(a.output),
                '--execution-repeats', str(a.execution_repeats), '--query-timeout', str(a.query_timeout),
                '--limit', str(a.limit)]
            job = dict(dataset=dataset, method=method, status='running', command=command,
                       result=str(result), historical_reference=reference)
            manifest['jobs'].append(job)
            checkpoint()
            tick = time.perf_counter()
            from native_duckdb.local_servers import server
            with (a.output / f'{dataset}_{method}.log').open('w') as log:
                try:
                    with server(method, a.output / f'{dataset}_{method}_server.log'):
                        child = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                               env=dict(os.environ, PYTHONHASHSEED='0'))
                except Exception:
                    traceback.print_exc(file=log)
                    child = subprocess.CompletedProcess(command, 1)
            job.update(status='complete' if child.returncode == 0 else 'failed_or_partial',
                       exit_code=child.returncode, wall_seconds=time.perf_counter() - tick)
            checkpoint()
            print(dataset, method, job['status'], flush=True)
    manifest['status'] = 'complete_with_explicit_coverage' if all(j.get('exit_code', 0) == 0 for j in manifest['jobs']) else 'partial_failures'
    checkpoint()


if __name__ == '__main__':
    main()
