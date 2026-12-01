"""Exclusive, serial, fresh-build native DuckDB campaign; job-boundary resume."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time

from protocol import ROOT, HERE, audit, save, sha, validate_result
from recipes import stages
from timeout_retry import timeout_indices
from reporting import phase_median, timing_rows, censored, is_timeout, POLICY


@contextmanager
def postgres(attempt, required, version='16'):
    if not required:
        yield
        return
    binary = ROOT / ('.server/postgres' + version + '/bin')
    cluster = attempt / 'standalone-postgres'
    socket = attempt / 'socket'
    socket.mkdir()
    with (attempt / 'postgres-control.log').open('w') as log:
        subprocess.run([str(binary / 'initdb'), '-D', str(cluster), '-A', 'trust', '--no-locale'], check=True, stdout=log, stderr=log)
        command = [str(binary / 'postgres'), '-D', str(cluster), '-k', str(socket), '-p', '55432', '-h', '',
                   '-c', 'max_parallel_workers_per_gather=0', '-c', 'jit=off', '-c', 'autovacuum=off']
        child = subprocess.Popen(command, stdout=log, stderr=log)
        try:
            for _ in range(100):
                if child.poll() is not None:
                    raise RuntimeError('PostgreSQL exited; inspect postgres-control.log')
                ready = subprocess.run([str(binary / 'pg_isready'), '-h', str(socket), '-p', '55432'], stdout=subprocess.DEVNULL)
                if ready.returncode == 0:
                    break
                time.sleep(.1)
            else:
                raise RuntimeError('PostgreSQL startup timed out')
            os.environ['CARDEST_POSTGRES_PG_DSN'] = f'dbname=postgres host={socket} port=55432'
            yield
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def report(manifest, output):
    import statistics
    records = []
    data_by_job = {}
    def quantile(values, probability):
        if not values:
            return None
        ordered = sorted(values)
        at = (len(ordered) - 1) * probability
        low = int(at)
        high = min(low + 1, len(ordered) - 1)
        return ordered[low] + (ordered[high] - ordered[low]) * (at - low)
    for job in manifest['jobs']:
        state = output / job['id'] / 'status.json'
        if not state.exists():
            continue
        status = json.loads(state.read_text())
        row = dict(dataset=job['dataset'], method=job['method'], status=status['status'], queries=0,
                   successful_queries=0, execution_mean_ms=None, e2e_mean_ms=None)
        row['display_name'] = job.get('display_name', job['method'])
        if status.get('result'):
            data = json.loads((output / status['result']).read_text())
            data_by_job[(job['dataset'], job['method'])] = data
            row['timeout_retry'] = data.get('timeout_retry')
            row['query_timeout_seconds'] = data['configuration'].get('query_timeout_seconds', 60)
            if sha(output / status['result']) != status['result_sha256']:
                raise ValueError('Result changed since completion')
            issues = validate_result(data, manifest['datasets'][job['dataset']]['queries'], status.get('limit', 0))
            good = [r for r in data['rows'] if len(r['warmups']) == 1 and len(r['end_to_end']) == 3
                    and all(s['status'] == 'ok' for s in r['warmups'] + r['end_to_end'])]
            timed = list(timing_rows(data).values())
            row.update(queries=len(data['rows']), successful_queries=len(good), issues=issues,
                       result=status['result'], metrics=data['metrics'], timing_queries=len(timed),
                       censored_queries=sum(censored(r) for r in timed),
                       censored_repetitions=sum(is_timeout(s) for r in timed for s in r['end_to_end']))
            ce = [r for r in data['rows'] if r.get('estimate') is not None]
            row['ce_successful_queries'] = len(ce)
            for field, target in [('execution_seconds', 'execution'), ('total_seconds', 'e2e'),
                                  ('estimation_and_bridge_seconds', 'all_subplan_ce'),
                                  ('native_planning_seconds', 'native_planning')]:
                values = [value*1000 for r in timed if (value := phase_median(r,field)) is not None]
                row[target+'_coverage']=len(values)
                row[target + '_mean_ms'] = statistics.mean(values) if values else None
                for probability, label in [(.5, 'median'), (.95, 'p95'), (.99, 'p99')]:
                    row[target + '_' + label + '_ms'] = quantile(values, probability)
            for probability, label in [(.5, 'median'), (.95, 'p95'), (.99, 'p99')]:
                row['qerror_' + label] = quantile([r['qerror'] for r in ce], probability)
                row['standalone_ce_' + label + '_ms'] = quantile([r['estimation_seconds'] * 1000 for r in ce], probability)
        records.append(row)
    for row in records:
        baseline = data_by_job.get((row['dataset'], 'conditional'))
        other = data_by_job.get((row['dataset'], row['method']))
        if not baseline or not other:
            continue
        def good_rows(data):
            return {r['index']: r for r in data['rows'] if len(r['warmups']) == 1 and len(r['end_to_end']) == 3
                    and all(s['status'] == 'ok' for s in r['warmups'] + r['end_to_end'])}
        left, right = timing_rows(baseline), timing_rows(other)
        pairs = []
        for index in sorted(left.keys() & right.keys()):
            a, b = left[index], right[index]
            if (a['sql'], a['truth']) != (b['sql'], b['truth']):
                raise ValueError('Paired comparison workload mismatch')
            pairs.append(dict(index=index,
                cc_seconds=phase_median(a,'total_seconds'), method_seconds=phase_median(b,'total_seconds'),
                cc_censored=censored(a),method_censored=censored(b)))
        ratios=[p['method_seconds']/p['cc_seconds'] for p in pairs]
        row['cc_comparison'] = dict(matched_queries=len(pairs), pairs=pairs,
            method_over_cc_total=sum(p['method_seconds'] for p in pairs) / sum(p['cc_seconds'] for p in pairs) if pairs else None,
            method_over_cc_median=statistics.median(ratios) if ratios else None,
            method_over_cc_geomean=math.exp(statistics.mean(math.log(r) for r in ratios)) if ratios else None,
            interpretation='method/CC >1 means CC faster; matching SQL/truth; timeout repetitions capped at 120 seconds')
    save(output / 'summary.json', dict(rows=records, expected_jobs=len(manifest['jobs']),
        protocol=manifest['protocol'], note=POLICY))
    import csv
    with (output / 'summary.csv').open('w') as f:
        fields = ['dataset', 'method', 'status', 'queries', 'successful_queries', 'timing_queries', 'censored_queries', 'execution_mean_ms', 'e2e_mean_ms']
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(records)
    lines = ['# Native DuckDB PK+FK server results', '',
             'One untimed warmup and three timed repetitions. Times are query medians, then workload aggregates. Partial coverage remains explicit.',
             'Current query timeout: %s seconds. Recorded timeout retries replace the earlier query results; successful earlier queries retain their original timing samples. Original attempts remain immutable.' % manifest['protocol'].get('query_timeout_seconds', 60), '',
             POLICY, '',
             '| Dataset | Method | Status | Successful queries | Timed/capped queries | Censored queries | E2E mean ms | Execution mean ms |',
             '|---|---|---|---|---:|---:|---:|---:|']
    for r in records:
        def fmt(value):
            return '—' if value is None else '%.4f' % value
        lines.append(f"| {r['dataset']} | {r['display_name']} | {r['status']} | {r['successful_queries']}/{r['queries']} | {r.get('timing_queries',0)} | {r.get('censored_queries',0)} | {fmt(r['e2e_mean_ms'])} | {fmt(r['execution_mean_ms'])} |")
    for r in records:
        if r.get('timeout_retry'):
            lines.extend(['', '%s / %s: replacement timeout results at %s seconds for query indices %s; original evidence retained.' % (
                r['dataset'], r['display_name'], r['timeout_retry']['timeout_seconds'], r['timeout_retry']['indices'])])
    (output / 'report.md').write_text('\n'.join(lines) + '\n')
    return records


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['audit', 'plan', 'run', 'report'])
    p.add_argument('--manifest', type=Path, default=HERE / 'manifest.json')
    p.add_argument('--output', type=Path, default=ROOT / 'server_runs/native_pkfk')
    p.add_argument('--dataset', action='append')
    p.add_argument('--method', action='append')
    p.add_argument('--limit', type=int, default=0, help='Smoke checks only; use a separate output directory')
    p.add_argument('--retry-failed', action='store_true')
    p.add_argument('--retry-timeouts', action='store_true', help='Rerun only timed-out queries in otherwise finished jobs')
    p.add_argument('--resume-query-results',type=Path,help='Retain verified completed query samples from an interrupted attempt')
    a = p.parse_args()
    if a.limit < 0:
        p.error('--limit must be nonnegative')
    m = json.loads(a.manifest.read_text())
    audit(m)
    if a.action == 'audit':
        print('Package inputs and latest native integration hashes verified')
        return 0
    out = a.output.resolve()
    jobs = [j for j in m['jobs'] if (not a.dataset or j['dataset'] in a.dataset)
            and (not a.method or j['method'] in a.method)]
    if not jobs:
        p.error('No matching jobs')
    if a.resume_query_results and len(jobs)!=1:
        p.error('--resume-query-results requires one selected dataset/method')
    if a.action == 'plan':
        print(json.dumps([dict(job=j['id'], stages=stages(j, out / j['id'] / 'attempt-001')[0]) for j in jobs], indent=2))
        return 0
    if a.action == 'report':
        report(m, out)
        return 0
    out.mkdir(parents=True, exist_ok=True)
    for name, value in [('manifest.json', m), ('run_configuration.json', dict(limit=a.limit, protocol=m['protocol']))]:
        frozen = out / name
        if frozen.exists() and json.loads(frozen.read_text()) != value:
            raise ValueError('Output belongs to a different manifest/protocol; choose a new output')
        save(frozen, value)
    env = dict(CARDEST_BUILD_DIR=str(ROOT / '.server/build'),
               CARDEST_REPRO_CONFIG=str(ROOT / '.server/reproduction.json'),
               CARDEST_NATIVE_DUCKDB_LIBRARY=str(ROOT / '.server/duckdb-build/src/libduckdb.so'),
               CARDEST_NATIVE_MANIFEST=str(a.manifest.resolve()), CARDEST_NATIVE_LIMIT=str(a.limit),
               PYTHONHASHSEED='0')
    for key in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMBA_NUM_THREADS', 'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
        env[key] = '1'
    os.environ.update(env)
    if not Path(env['CARDEST_NATIVE_DUCKDB_LIBRARY']).is_file():
        raise FileNotFoundError('Run setup_linux.sh first')
    build_metadata = Path(env['CARDEST_NATIVE_DUCKDB_LIBRARY']).parent / 'build_manifest.json'
    built = json.loads(build_metadata.read_text())
    if built['library_sha256'] != sha(env['CARDEST_NATIVE_DUCKDB_LIBRARY']) or built['integration_sources'] != m['integration_sources']:
        raise ValueError('Binary or integration source changed since validated build')
    save(out / ('environment-' + str(time.time_ns()) + '.json'), dict(platform=platform.platform(),
        python=sys.version, cpu=Path('/proc/cpuinfo').read_text() if Path('/proc/cpuinfo').exists() else None,
        memory=Path('/proc/meminfo').read_text() if Path('/proc/meminfo').exists() else None,
        environment=env, library_sha256=sha(env['CARDEST_NATIVE_DUCKDB_LIBRARY'])))
    lock = ROOT / 'full_scale_benchmark/results/benchmark_machine.lock'
    lock.parent.mkdir(parents=True, exist_ok=True)
    failed = []
    with lock.open('a') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for job in jobs:
            home = out / job['id']
            state = home / 'status.json'
            prior = json.loads(state.read_text()) if state.exists() else None
            retry = None
            if prior and prior['status'] in ('complete', 'complete_with_query_failures'):
                if sha(out / prior['result']) != prior['result_sha256']:
                    raise ValueError('Completed evidence changed')
                data = json.loads((out / prior['result']).read_text())
                indices = timeout_indices(data) if a.retry_timeouts else []
                if not indices:
                    continue
                retry = dict(source=str(out / prior['result']), source_sha256=prior['result_sha256'],
                             indices=indices, source_timeout_seconds=data['configuration'].get('query_timeout_seconds', 60),
                             timeout_seconds=m['protocol'].get('query_timeout_seconds', 60),
                             policy='One new untimed warmup and three timed repetitions for each previously timed-out query; all other rows retained verbatim')
            if prior and not retry and not a.retry_failed:
                failed.append(job['id'])
                print('Retaining incomplete/failed job; use --retry-failed:', job['id'])
                continue
            attempt = home / ('attempt-%03d' % (len(list(home.glob('attempt-*'))) + 1))
            attempt.mkdir(parents=True)
            if prior:
                save(attempt/'prior_status.json',prior)
            save(attempt / 'job.json', job)
            if retry:
                save(attempt / 'retry_spec.json', retry)
            record = dict(status='running', attempt=str(attempt.relative_to(out)), limit=a.limit, stages=[])
            save(state, record)
            started = time.monotonic()
            try:
                commands, extra = stages(job, attempt)
                if a.resume_query_results:
                    source=a.resume_query_results.resolve()
                    spec=attempt/'completion_resume_spec.json'
                    save(spec,dict(source=str(source),source_sha256=sha(source)))
                    extra['CARDEST_NATIVE_COMPLETION_SPEC']=str(spec)
                if retry:
                    extra['CARDEST_NATIVE_RETRY_SPEC'] = str(attempt / 'retry_spec.json')
                if job['method'] == 'wanderjoin' and job['dataset'] != 'skew':
                    conf = json.loads((ROOT / '.server/reproduction.json').read_text())
                    cluster = attempt / 'xdb-data'
                    with (attempt / 'xdb-initdb.log').open('w') as log:
                        subprocess.run([str(ROOT / '.server/xdb/bin/initdb'), '-D', str(cluster),
                                        '-A', 'trust', '--no-locale'], check=True, stdout=log, stderr=log)
                    conf['paths']['xdb_data'] = str(cluster)
                    save(attempt / 'reproduction.json', conf)
                    extra['CARDEST_REPRO_CONFIG'] = str(attempt / 'reproduction.json')
                with postgres(attempt, job['method'] in ('postgres', 'postgres19', 'factorjoin_job_sampling'),
                              version='19' if job['method'] == 'postgres19' else '16'):
                    for index, command in enumerate(commands):
                        wrapped = [command[0], str(HERE / 'worker.py'), '--job', str(attempt / 'job.json'),
                                   '--attempt', str(attempt), *command[1:]]
                        with (attempt / ('stage-%02d.log' % index)).open('w') as log:
                            child = subprocess.Popen(wrapped, cwd=ROOT, env=dict(os.environ, **extra),
                                                     stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                            try:
                                code = child.wait(timeout=job['job_limit_seconds'])
                            finally:
                                # Stop any orphan training workers in this stage's process group.
                                try:
                                    os.killpg(child.pid, signal.SIGTERM)
                                except ProcessLookupError:
                                    pass
                                if child.poll() is None:
                                    try:
                                        child.wait(timeout=10)
                                    except subprocess.TimeoutExpired:
                                        os.killpg(child.pid, signal.SIGKILL)
                                        child.wait()
                        record['stages'].append(dict(argv=wrapped, exit_code=code))
                        save(state, record)
                        if code:
                            raise RuntimeError('Stage failed; inspect stage log')
                result = attempt / 'measurement/result.json'
                data = json.loads(result.read_text())
                if data['status'] not in ('complete', 'complete_with_query_failures'):
                    raise ValueError('Measurement did not finish')
                issues = validate_result(data, m['datasets'][job['dataset']]['queries'], a.limit)
                record.update(status='complete_with_query_failures' if issues else 'complete',
                              result=str(result.relative_to(out)), result_sha256=sha(result), issues=issues)
            except (Exception, KeyboardInterrupt) as error:
                record.update(status='failed', error=repr(error))
                failed.append(job['id'])
                if isinstance(error, KeyboardInterrupt):
                    save(state, record)
                    raise
            finally:
                record['wall_seconds'] = time.monotonic() - started
                save(state, record)
            print(job['id'], record['status'], flush=True)
            report(m, out)
    return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
