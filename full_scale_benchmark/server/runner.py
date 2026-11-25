"""Serial, resumable Linux campaign driver. No historical metrics are substituted."""
import argparse
import fcntl
import hashlib
import json
import os
import platform
import shutil
from pathlib import Path
import signal
import subprocess
import sys
import time
from freeze import ROOT, HERE, sha
from recipes import recipe


def save(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');tmp.replace(path)


def audit(manifest, code=True):
    bad=[]
    for item in manifest['inputs']+([manifest['paper']]+manifest.get('supplementary_papers',[]) if code else []):
        p=ROOT/item['path']
        if not p.is_file() or sha(p)!=item['sha256']:bad.append(item['path'])
    lock=HERE/'locks/code.json'
    if code and lock.exists():
        for item in json.loads(lock.read_text()):
            p=ROOT/item['path']
            if not p.is_file() or sha(p)!=item['sha256']:bad.append(item['path'])
    if bad:raise ValueError('Missing/changed frozen inputs: '+str(bad))


def results(attempt, job):
    paths=list((attempt/'evaluation').rglob('result.json'))
    expected='ours' if job['method'] in ('block','workload_block','conditional') else job['method'].replace('_relationship','').replace('_interpreted','')
    found=[]
    for p in paths:
        r=json.loads(p.read_text())
        if r.get('dataset')==job['dataset'] and r.get('method')==expected:found.append((p,r))
    if len(found)!=1:raise ValueError(f'Expected one final result, found {len(found)}')
    return found[0]


def verified_complete(prior, output):
    """Skip only an intact terminal result; corruption requires explicit attention."""
    if prior.get('status') not in ('complete','complete_with_query_failures'):
        return False
    result=output/prior['result']
    if not result.is_file() or sha(result)!=prior.get('result_sha256'):
        raise ValueError('Completed result missing or changed: '+str(result))
    return True


def monitor(argv, log, resources, result_dir, limit, prep_limit):
    import psutil
    def swap():
        try:
            v=psutil.swap_memory();return dict(used=v.used,sin=v.sin,sout=v.sout)
        except (OSError,psutil.Error):return dict(used=None,sin=None,sout=None)
    before=swap()
    def delta(v,key):return v[key]-before[key] if v[key] is not None and before[key] is not None else None
    start=time.monotonic();reason=None;peak=None
    with log.open('w') as output, resources.open('w') as samples:
        child=subprocess.Popen(argv,cwd=ROOT,stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
        process=psutil.Process(child.pid)
        def interrupted(signum,frame):raise KeyboardInterrupt
        old_int=signal.signal(signal.SIGINT,interrupted);old_term=signal.signal(signal.SIGTERM,interrupted)
        try:
            while child.poll() is None:
                elapsed=time.monotonic()-start
                try:
                    family=[process]+process.children(recursive=True)
                    rss=sum(p.memory_info().rss for p in family if p.is_running())
                    peak=max(peak or 0,rss)
                except (psutil.Error,OSError):rss=None
                v=swap()
                sample=dict(elapsed_seconds=elapsed,tree_rss_bytes=rss,system_swap_used=v['used'],
                            swap_in_delta=delta(v,'sin'),swap_out_delta=delta(v,'sout'))
                pressure=Path('/proc/pressure/memory')
                if pressure.exists():sample['memory_pressure']=pressure.read_text()
                samples.write(json.dumps(sample)+'\n');samples.flush()
                online=False
                for p in result_dir.rglob('result.json'):
                    try:
                        r=json.loads(p.read_text())
                        if r.get('rows') or r.get('stage') in ('query_execution','finished'):online=True
                    except (ValueError,OSError):pass
                if elapsed>limit:reason='job_time_limit'
                elif not online and elapsed>prep_limit:reason='preprocessing_time_limit'
                if reason:break
                try:child.wait(timeout=1)
                except subprocess.TimeoutExpired:pass
        finally:
            # Includes Ctrl-C, SIGTERM, timeout, errors and orphan upstream pools.
            try:os.killpg(child.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid,signal.SIGKILL);child.wait()
            signal.signal(signal.SIGINT,old_int);signal.signal(signal.SIGTERM,old_term)
    after=swap()
    return dict(exit_code=child.returncode,reason=reason,wall_seconds=time.monotonic()-start,
        peak_tree_rss_bytes=peak,tree_rss_note='Sum of process RSS; shared pages can be double-counted; null if unavailable',
        system_swap_in_delta=delta(after,'sin'),system_swap_out_delta=delta(after,'sout'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['audit','plan','run','report'])
    p.add_argument('--manifest',type=Path,default=HERE/'manifest.json')
    p.add_argument('--output',type=Path,default=ROOT/'server_runs/main')
    p.add_argument('--suite',choices=['main','partition_ablation','tkhist','all'],default='main')
    p.add_argument('--dataset',action='append');p.add_argument('--method',action='append')
    p.add_argument('--retry-failed',action='store_true')
    a=p.parse_args();m=json.loads(a.manifest.read_text());out=a.output.resolve()
    if a.action=='audit':audit(m);print('Frozen inputs and code verified');return
    if a.action=='report':
        from report import generate
        generate(m,out);return
    jobs=[j for j in m['jobs'] if (a.suite=='all' or j['suite']==a.suite) and
          (not a.dataset or j['dataset'] in a.dataset) and (not a.method or j['method'] in a.method)]
    if a.action=='plan':
        print(json.dumps([dict(job=j['id'],stages=recipe(ROOT,j,out/j['id']/'attempt-001')[0]) for j in jobs],indent=2));return
    audit(m)
    out.mkdir(parents=True,exist_ok=True)
    stamp=sha(a.manifest);old=out/'manifest.json'
    if old.exists() and sha(old)!=stamp:raise ValueError('Output belongs to another frozen manifest')
    if not old.exists():old.write_bytes(a.manifest.read_bytes())
    save(out/('environment-'+str(time.time_ns())+'.json'),dict(platform=platform.platform(),python=sys.version,uname=list(platform.uname()),
        cpuinfo=Path('/proc/cpuinfo').read_text() if Path('/proc/cpuinfo').exists() else None,
        meminfo=Path('/proc/meminfo').read_text() if Path('/proc/meminfo').exists() else None,
        note='Installation package versions and build configuration are retained under .server/'))
    os.environ['CARDEST_SERVER_MANIFEST']=str(a.manifest.resolve())
    os.environ['CARDEST_BUILD_DIR']=str(ROOT/'.server/build')
    os.environ['CARDEST_REPRO_CONFIG']=str(ROOT/'.server/reproduction.json')
    for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[k]='1'
    os.environ['PYTHONHASHSEED']='0'
    lock=ROOT/'full_scale_benchmark/results/benchmark_machine.lock'
    lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as held:
        fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for job in jobs:
            home=out/job['id'];state=home/'status.json'
            prior=json.loads(state.read_text()) if state.exists() else {}
            if verified_complete(prior,out):continue
            if prior and not a.retry_failed:
                print('Retained incomplete/failed job; use --retry-failed:',job['id']);continue
            n=len(list(home.glob('attempt-*')))+1;attempt=home/f'attempt-{n:03d}'
            attempt.mkdir(parents=True);save(attempt/'configuration.json',job)
            stages,env=recipe(ROOT,job,attempt)
            record=dict(status='running',attempt=str(attempt.relative_to(out)),stages=[],manifest_sha256=stamp)
            save(state,record);begin=time.monotonic()
            try:
                # Each database-backed method retains its own stopped cluster.
                # This avoids accumulating earlier XDB tables in later jobs.
                conf=json.loads((ROOT/'.server/reproduction.json').read_text())
                if job['method'] in ('price','wanderjoin'):
                    kind='postgres' if job['method']=='price' else 'xdb'
                    cluster=attempt/(kind+'-data')
                    with (attempt/'initdb.log').open('w') as log:
                        subprocess.run([str(ROOT/'.server'/kind/'bin/initdb'),'-D',str(cluster),'-A','trust','--encoding=UTF8','--locale=C'],stdout=log,stderr=log,check=True,timeout=120)
                    conf['paths']['pg_data' if kind=='postgres' else 'xdb_data']=str(cluster)
                save(attempt/'reproduction.json',conf)
                os.environ['CARDEST_REPRO_CONFIG']=str(attempt/'reproduction.json')
                if job['method']=='price':
                    shutil.copy2(ROOT/'full_scale_benchmark/vendor/PRICE/results/model_params.pth',attempt/'published-price-checkpoint.pth')
                for i,argv in enumerate(stages):
                    wrapped=[argv[0],str(HERE/'worker.py'),str(attempt/'configuration.json'),*argv[1:]]
                    command=['env',*[k+'='+v for k,v in env.items()],*wrapped]
                    detail=dict(argv=command,status='running');record['stages'].append(detail);save(state,record)
                    measured=monitor(command,attempt/f'stage-{i:02d}.log',attempt/f'resources-{i:02d}.jsonl',attempt/'evaluation',
                        max(1,job['job_limit_seconds']-(time.monotonic()-begin)),job['preprocessing_limit_seconds'])
                    detail.update(measured,status='finished');save(state,record)
                    if measured['exit_code'] and i<len(stages)-1:raise RuntimeError('Preparation stage failed')
                    if measured['reason']:raise RuntimeError(measured['reason'])
                path,r=results(attempt,job)
                expected=m['datasets'][job['dataset']]['queries']
                if [{k:z[k] for k in ('index','sql','truth')} for z in r['rows']] != expected:raise ValueError('Incomplete or different workload')
                terminal=('complete','partial_query_failures','partial_execution_failures','partial_failures')
                if r.get('status') not in terminal:raise ValueError('Worker did not reach a terminal result')
                if record['stages'][-1]['exit_code'] and r['status']=='complete':raise ValueError('Nonzero exit despite complete result; inspect log')
                failures=any(z.get('error') or any(e.get('status')!='ok' for e in z.get('end_to_end',[])) for z in r['rows'])
                record.update(status='complete' if r['status']=='complete' and not failures else 'complete_with_query_failures',
                    result=str(path.relative_to(out)),result_sha256=sha(path))
            except (Exception,KeyboardInterrupt) as e:
                record.update(status='failed',error=repr(e))
                if isinstance(e,KeyboardInterrupt):save(state,record);raise
            finally:
                record['wall_seconds']=time.monotonic()-begin;save(state,record)
            print(job['id'],record['status'],flush=True)
            from report import generate
            generate(m,out)

if __name__=='__main__':main()
