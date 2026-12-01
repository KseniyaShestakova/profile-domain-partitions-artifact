"""Run native-optimizer JOB-light measurements serially, preserving old evidence."""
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

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / 'full_scale_benchmark'
REP = HERE / 'reproduction'
sys.path[:0] = [str(HERE), str(REP)]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def saved_cpp(args):
    import run_one
    from interleave_conditional_counts import Session
    import native_api as native
    from repro_paths import artifact_path, inference_state_path
    sources = json.loads((ROOT / 'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    if args.worker == 'serial_voptimal':
        serial = HERE / 'results/serial_voptimal_baseline_20261124/imdb_full/ours/result.json'
        selected = dict(source=str(serial), sha256=sha(serial))
    else:
        selected = sources['imdb_full']['sources'][args.worker]
    path = artifact_path(selected['source'])
    if sha(path) != selected['sha256']:
        raise ValueError('Changed source evidence')
    previous = json.loads(path.read_text())
    state = inference_state_path(path, packed=args.worker in ('conditional', 'serial_voptimal'))
    native.lib.ce_session_open.argtypes = [C.c_char_p, C.POINTER(C.c_void_p)]
    native.lib.ce_session_estimate.argtypes = [C.c_void_p, C.c_char_p, C.POINTER(C.c_double), C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes = [C.c_void_p]
    native.lib.ce_session_close.restype = None

    def factory(*unused):
        estimator = Session(state)
        estimator.metrics = dict(previous['metrics'],
                                 source_result=str(path), source_result_sha256=sha(path),
                                 inference_state=str(state), inference_state_sha256=sha(state),
                                 preprocessing_attribution='Historical saved synopsis; no retraining in native optimizer rerun')
        return estimator

    run_one.adapter = lambda method: factory
    settings = argparse.Namespace(dataset='imdb_full', method='ours', output=str(args.output),
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=args.query_timeout,
        limit=args.limit, skip_execution=False, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000, exit_after_final_save=True)
    raise SystemExit(run_one.run(settings))


def extra_worker(args):
    import run_one
    from native_duckdb.saved_estimators import load
    run_one.adapter = lambda method: lambda *a: load(args.worker, *a)
    method = dict(deepdb_relationship='deepdb', tkhist='tkhist', price='price',
                  postgres='postgres', wanderjoin='wanderjoin')[args.worker]
    settings = argparse.Namespace(dataset='imdb_full', method=method, output=str(args.output),
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=args.query_timeout,
        limit=args.limit, skip_execution=False, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000, exit_after_final_save=True)
    raise SystemExit(run_one.run(settings))


def report(output):
    jobs = json.loads((output / 'jobs.json').read_text())
    summaries = []
    for job in jobs['jobs']:
        files = list((output / job['method']).glob('imdb_full/*/result.json'))
        if not files:
            summaries.append(dict(method=job['method'], status=job['status'], ce=0, e2e=0))
            continue
        path = files[0]
        data = json.loads(path.read_text())
        good = [r for r in data['rows'] if r.get('estimate') is not None]
        complete = [r for r in good if len(r.get('end_to_end', [])) == jobs['execution_repeats']
                    and all(e['status'] == 'ok' for e in r['end_to_end'])]
        med = lambda row, key: statistics.median(e[key] for e in row['end_to_end']) * 1000
        summary = dict(method=job['method'], status=data['status'], ce=len(good), e2e=len(complete),
                       result=str(path.relative_to(ROOT)), result_sha256=sha(path))
        if good:
            summary['q50'] = statistics.median(r['qerror'] for r in good)
        if complete:
            for key, label in [('planning_and_estimation_seconds', 'planning_mean_ms'),
                               ('execution_seconds', 'execution_mean_ms'), ('total_seconds', 'e2e_mean_ms')]:
                summary[label] = statistics.mean(med(r, key) for r in complete)
            summary['e2e_median_ms'] = statistics.median(med(r, 'total_seconds') for r in complete)
            summary['verified_physical_estimates'] = sum(len(e.get('physical_estimates_verified', []))
                                                         for r in complete for e in r['end_to_end'])
        summaries.append(summary)
    (output / 'summary.json').write_text(json.dumps(summaries, indent=2) + '\n')
    lines = ['# Native DuckDB cardinality injection: full IMDb / JOB-light', '',
        '70 queries on the existing full six-table numeric projection. Each repetition obtains fresh '
        'connected-subquery estimates, installs them in the patched DuckDB 1.4.5 optimizer, prepares '
        'unrestricted SQL with all native optimizer passes enabled, and executes the prepared plan. '
        'Physical scan/join estimates and consumed native-search estimates are retained. Missing '
        'subplan estimates fail the attempt; there is no estimate fallback. DuckDB is the native-CE '
        'control. Other synopses retain their attributed historical construction costs. '
        'EXPLAIN auditing and shared data loading are outside online time. CE+bridge, native planning '
        'and execution are recorded separately. Three repetitions per successful query; summaries '
        'use per-query medians. No manuscript or historical measurements are overwritten.', '',
        '| Method | CE | E2E | q50 | Plan+CE mean ms | Execution mean ms | E2E mean ms |',
        '|---|---:|---:|---:|---:|---:|---:|']
    for r in summaries:
        f = lambda key: f'{r[key]:.3f}' if key in r else '—'
        lines.append(f"| {r['method']} | {r['ce']}/70 | {r['e2e']}/70 | {f('q50')} | "
                     f"{f('planning_mean_ms')} | {f('execution_mean_ms')} | {f('e2e_mean_ms')} |")
    lines += ['', 'These measurements use the patched engine for every comparator, including the '
              'native control. Historical shared-order timings use a different protocol and cohort; '
              'their ratios are not controlled native-versus-external speedups.', '']
    (output / 'report.md').write_text('\n'.join(lines))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--library', type=Path, required=True)
    p.add_argument('--methods', nargs='+', default=['conditional', 'block', 'workload_block', 'duckdb',
                                                  'factorjoin', 'bayescard', 'deepdb', 'deepdb_python', 'lpbound'])
    p.add_argument('--worker', choices=['conditional', 'block', 'workload_block', 'serial_voptimal',
                                      'deepdb_relationship', 'tkhist', 'price', 'postgres', 'wanderjoin'])
    p.add_argument('--execution-repeats', type=int, default=3)
    p.add_argument('--query-timeout', type=float, default=60)
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--report-only', action='store_true')
    p.add_argument('--after-campaign', type=Path, help='Wait for this jobs.json to finish before starting')
    a = p.parse_args()
    a.output, a.library = a.output.resolve(), a.library.resolve()
    os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'] = str(a.library)
    if a.worker:
        if a.worker in ('conditional', 'block', 'workload_block', 'serial_voptimal'):
            saved_cpp(a)
        else:
            extra_worker(a)
    if a.report_only:
        report(a.output)
        return
    if a.after_campaign:
        while True:
            try:
                state = json.loads(a.after_campaign.read_text()).get('status')
            except json.JSONDecodeError:
                state = 'running'
            if state != 'running':
                break
            time.sleep(5)
    a.output.mkdir(parents=True, exist_ok=False)
    py = sys.executable
    artifacts = HERE / 'results'
    commands = {}
    for method in ('conditional', 'block', 'workload_block', 'serial_voptimal',
                   'deepdb_relationship', 'tkhist', 'price', 'postgres', 'wanderjoin'):
        commands[method] = [py, str(Path(__file__).resolve()), '--worker', method,
            '--library', str(a.library), '--output', str(a.output / method),
            '--execution-repeats', str(a.execution_repeats), '--query-timeout', str(a.query_timeout),
            '--limit', str(a.limit)]
    commands['duckdb'] = [py, str(HERE / 'run_one.py'), 'imdb_full', 'duckdb',
        '--output', str(a.output / 'duckdb'), '--execution-repeats', str(a.execution_repeats),
        '--query-timeout', str(a.query_timeout), '--limit', str(a.limit)]
    for method, script, artifact in [
        ('factorjoin', 'factorjoin_imdb.py', 'factorjoin_original_imdb_20261109'),
        ('bayescard', 'bayescard_imdb.py', 'bayescard_original_20261105'),
        ('deepdb', 'deepdb_imdb.py', 'deepdb_original_20261105'),
        ('deepdb_python', 'deepdb_imdb.py', 'deepdb_original_20261105'),
        ('lpbound', 'lpbound_common.py', 'lpbound_original_imdb_20261109')]:
        commands[method] = [py, str(REP / script), '--artifact', str(artifacts / artifact),
                            '--output', str(a.output / method), '--execution-repeats', str(a.execution_repeats)]
        if method == 'deepdb_python':
            commands[method].append('--interpreted')
        if method == 'lpbound':
            commands[method] += ['--dataset', 'imdb_full']
        elif a.limit:
            commands[method] += ['--limit', str(a.limit)]
    unknown = set(a.methods) - commands.keys()
    if unknown:
        raise ValueError(('Unknown methods', sorted(unknown)))
    manifest = dict(status='running', protocol='native_duckdb_injection', dataset='imdb_full',
                    execution_repeats=a.execution_repeats, library=str(a.library),
                    library_sha256=sha(a.library), jobs=[])
    def save():
        (a.output / 'jobs.json').write_text(json.dumps(manifest, indent=2) + '\n')
    save()
    for method in a.methods:
        command = commands[method]
        job = dict(method=method, command=command, status='running')
        manifest['jobs'].append(job)
        save()
        tick = time.perf_counter()
        from native_duckdb.local_servers import server
        with (a.output / (method + '.log')).open('w') as log:
            try:
                with server(method, a.output / (method + '_server.log')):
                    child = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                           env=dict(os.environ, PYTHONHASHSEED='0'))
            except Exception:
                traceback.print_exc(file=log)
                child = subprocess.CompletedProcess(command, 1)
        job.update(status='complete' if child.returncode == 0 else 'failed_or_partial',
                   exit_code=child.returncode, wall_seconds=time.perf_counter() - tick)
        save()
        report(a.output)
        print(method, job['status'], job['wall_seconds'], flush=True)
    manifest['status'] = 'complete' if all(j['exit_code'] == 0 for j in manifest['jobs']) else 'partial_failures'
    save()
    report(a.output)


if __name__ == '__main__':
    main()
