"""Exclusive supplemental WanderJoin sweep on the already provisioned EC2 host."""
import argparse
import copy
import datetime
import fcntl
import json
import os
from pathlib import Path
import platform
import signal
import shutil
import subprocess
import sys
import tarfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT/'full_scale_benchmark/server_native_duckdb')]
from protocol import sha, save, validate_result
from report import report


def jobs(base):
    result = []
    for ds in ('stats','imdb_full','financial','skew'):
        original = next(j for j in base['jobs'] if j['dataset']==ds and j['method']=='wanderjoin')
        for budget in (1,10):
            j = copy.deepcopy(original)
            j.update(id='%s__wanderjoin_%dms' % (ds,budget), direct=True,
                     job_limit_seconds=48*3600, display_name='WanderJoin (%d ms)' % budget)
            j['configuration']['wanderjoin_budget_ms'] = budget
            result.append(j)
    return result


def preflight(min_free_gib=40):
    payload = json.loads((HERE/'payload.json').read_text())
    for name, digest in payload.items():
        if not (ROOT/name).is_file() or sha(ROOT/name)!=digest:
            raise ValueError('Changed/missing pinned file: '+name)
    base = json.loads((HERE/'base_manifest.json').read_text())
    inventory = {r['path']:r['sha256'] for r in base['files']}
    for dataset, ds in base['datasets'].items():
        names = ds.get('data_files')
        if names is None:
            if dataset != 'skew':
                raise ValueError('Dataset lacks frozen data inventory: '+dataset)
            prefix = 'datasets/SKEW-2/variants/'+ds['case']+'/'
            names = [name for name in inventory if name.startswith(prefix)]
            if not names:
                raise ValueError('SKEW case lacks frozen data files')
            names += ['datasets/SKEW-2/manifest.json', 'skew2_study/data.py']
        for name in names:
            if name not in inventory or sha(ROOT/name)!=inventory[name]:
                raise ValueError('Frozen dataset changed: '+name)
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','AMD64'):
        raise ValueError('This package targets the existing Linux x86_64 server')
    library = ROOT/'.server/duckdb-build/src/libduckdb.so'
    build = json.loads(library.with_name('build_manifest.json').read_text())
    contract = json.loads((HERE/'engine_contract.json').read_text())
    # A new compiler/host need not emit the EC2 binary byte-for-byte. The local
    # build receipt and frozen integration sources remain mandatory checks.
    if build['library_sha256']!=sha(library):
        raise ValueError('DuckDB library differs from its local build receipt')
    if build['integration_sources']!=base['integration_sources']:
        raise ValueError('DuckDB integration build manifest differs')
    for entry in base['integration_sources']:
        if sha(ROOT/entry['path'])!=entry['sha256']:
            raise ValueError('Changed integration source: '+entry['path'])
    for name in ('.server/legacy/bin/python','.server/xdb/bin/postgres','.server/xdb/bin/initdb',
                 '.server/reproduction.json'):
        if not (ROOT/name).is_file():
            raise FileNotFoundError('Existing server installation required: '+name)
    if shutil.disk_usage(ROOT).free < min_free_gib*2**30:
        raise RuntimeError('Need at least %d GiB free for fresh XDB clusters and archives' % min_free_gib)
    subprocess.run([str(ROOT/'.server/legacy/bin/python'),'-c',
        'import duckdb,numpy,pandas,psycopg2; print("Estimator dependencies OK")'], check=True)
    print('Preflight passed: frozen inputs, integration sources and local build receipt; '
          'historical EC2 binary match='+str(sha(library)==contract['library_sha256']),flush=True)
    return base


def archive_results(output):
    destination = output.parent/(output.name+'-results.tar.gz')
    receipt_path = output.parent/(output.name+'-receipt.json')
    results = {str(p.relative_to(output)):json.loads(p.read_text()).get('result_sha256')
               for p in output.glob('*/status.json')}
    if destination.exists():
        receipt = json.loads(receipt_path.read_text())
        if receipt['sha256']!=sha(destination) or receipt['results']!=results:
            raise ValueError('Existing archive or completed result inventory changed')
        return destination
    # Never replace an already published archive with different evidence.
    temporary = destination.with_suffix('.tar.gz.tmp')
    with tarfile.open(temporary, 'w:gz', compresslevel=1) as archive:
        for path in sorted(output.rglob('*')):
            if path.is_file() and 'xdb-data' not in path.relative_to(output).parts:
                archive.add(path, arcname=str(Path(output.name)/path.relative_to(output)), recursive=False)
    with temporary.open('rb') as f:
        os.fsync(f.fileno())
    if destination.exists() and sha(destination)!=sha(temporary):
        raise FileExistsError('Use a fresh output directory; archive already exists')
    temporary.replace(destination)
    save(receipt_path,dict(archive=str(destination),
         sha256=sha(destination),bytes=destination.stat().st_size,results=results,
         note='Raw measurement JSON, estimates, repetitions, plans, logs and summaries; XDB heap files remain on server EBS.'))
    os.sync()
    return destination


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['preflight','smoke','run','report'])
    p.add_argument('--output', type=Path)
    p.add_argument('--retry-failed', action='store_true')
    p.add_argument('--archive', action='store_true')
    p.add_argument('--stop-after', action='store_true', help='Only after full terminal coverage and durable archive; AWS shutdown behavior must be Stop')
    a = p.parse_args()
    out = (a.output or ROOT/'server_runs'/('wanderjoin_smoke' if a.action=='smoke' else 'wanderjoin_budgets')).resolve()
    if a.action=='report':
        report(out); return 0
    base = preflight(20 if a.action=='run' else 40)
    if a.action=='preflight': return 0
    if a.stop_after and (a.action!='run' or not a.archive):
        p.error('--stop-after requires run --archive')
    if a.stop_after:
        subprocess.run(['sudo','-n','true'],check=True)
    manifest = copy.deepcopy(base)
    manifest['jobs'] = jobs(base)
    manifest['protocol'] = dict(base['protocol'],query_timeout_seconds=120,
        execution_repeats=3,untimed_warmups=1,threads=1,exclusive_machine=True,
        supplemental_walk_budgets_ms=[1,10], initial_samples=100)
    limit = 2 if a.action=='smoke' else 0
    out.mkdir(parents=True,exist_ok=True)
    identity = dict(manifest=manifest,limit=limit,payload=sha(HERE/'payload.json'))
    identity_path = out/'identity.json'
    if identity_path.exists() and json.loads(identity_path.read_text())!=identity:
        raise ValueError('Output directory belongs to a different protocol/package')
    save(identity_path,identity);save(out/'manifest.json',manifest)
    lock = ROOT/'full_scale_benchmark/results/benchmark_machine.lock'
    lock.parent.mkdir(parents=True,exist_ok=True)
    failures = []
    with lock.open('a') as held:
        fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
        save(out/'environment.json',dict(platform=platform.platform(),python=sys.version,
             started_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
             library_sha256=sha(ROOT/'.server/duckdb-build/src/libduckdb.so'),
             xdb_binary_sha256=sha(ROOT/'.server/xdb/bin/postgres')))
        for job in manifest['jobs']:
            home=out/job['id'];state=home/'status.json'
            previous=json.loads(state.read_text()) if state.exists() else None
            if previous and previous.get('status') in ('complete','complete_with_query_failures'):
                if sha(out/previous['result'])!=previous['result_sha256']:
                    raise ValueError('Completed result changed')
                continue
            if previous and not a.retry_failed:
                failures.append(job['id']);continue
            attempt=home/('attempt-%03d' % (len(list(home.glob('attempt-*')))+1))
            attempt.mkdir(parents=True)
            save(attempt/'job.json',job)
            status=dict(status='running',budget_ms=job['configuration']['wanderjoin_budget_ms'],limit=limit)
            save(state,status);start=time.monotonic()
            try:
                conf=json.loads((ROOT/'.server/reproduction.json').read_text())
                cluster=attempt/'xdb-data'
                with (attempt/'xdb-initdb.log').open('w') as log:
                    subprocess.run([str(ROOT/'.server/xdb/bin/initdb'),'-D',str(cluster),'-A','trust','--no-locale'],
                                   check=True,stdout=log,stderr=subprocess.STDOUT)
                conf['paths']['xdb_data']=str(cluster)
                save(attempt/'reproduction.json',conf)
                env=dict(os.environ,CARDEST_BUILD_DIR=str(ROOT/'.server/build'),
                    CARDEST_REPRO_CONFIG=str(attempt/'reproduction.json'),
                    CARDEST_NATIVE_DUCKDB_LIBRARY=str(ROOT/'.server/duckdb-build/src/libduckdb.so'),
                    CARDEST_NATIVE_MANIFEST=str(out/'manifest.json'),CARDEST_NATIVE_LIMIT=str(limit),PYTHONHASHSEED='0')
                for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):
                    env[key]='1'
                command=[str(ROOT/'.server/legacy/bin/python'),str(HERE/'worker.py'),
                         '--job',str(attempt/'job.json'),'--attempt',str(attempt)]
                with (attempt/'worker.log').open('w') as log:
                    child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                    try:
                        code=child.wait(timeout=job['job_limit_seconds'])
                    finally:
                        try: os.killpg(child.pid,signal.SIGTERM)
                        except ProcessLookupError: pass
                        if child.poll() is None:
                            try: child.wait(timeout=10)
                            except subprocess.TimeoutExpired:
                                os.killpg(child.pid,signal.SIGKILL);child.wait()
                if code: raise RuntimeError('Worker failed; see worker.log')
                path=attempt/'measurement/result.json';d=json.loads(path.read_text())
                if d['status'] not in ('complete','complete_with_query_failures'):
                    raise ValueError('Incomplete worker output')
                assert d['metrics']['budget_ms']==status['budget_ms']
                issues=validate_result(d,manifest['datasets'][job['dataset']]['queries'],limit)
                if limit and issues: raise ValueError('Smoke measurement failed: '+str(issues))
                status.update(status=d['status'],issues=issues,result=str(path.relative_to(out)),result_sha256=sha(path))
            except Exception as error:
                status.update(status='failed',error=repr(error));failures.append(job['id'])
            except KeyboardInterrupt:
                status.update(status='interrupted');save(state,status);raise
            finally:
                status['wall_seconds']=time.monotonic()-start;save(state,status)
            report(out)
            print(job['id'],status['status'],flush=True)
        report(out)
        if failures:
            print('Failed/incomplete jobs:',failures,flush=True);return 1
        if a.archive: print('Saved archive:',archive_results(out),flush=True)
        if a.stop_after:
            subprocess.run(['sudo','-n','shutdown','-h','+1'],check=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
