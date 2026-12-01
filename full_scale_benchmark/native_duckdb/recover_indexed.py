"""Serial checkpoint recovery after both indexed matrices; preserve failed attempts."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'full_scale_benchmark'),str(ROOT/'full_scale_benchmark/reproduction')]
from native_duckdb.run_matrix import save, sha, report
from native_duckdb.local_servers import server
from native_duckdb.indexed_campaign import combined_report


def verify_preserved(prior, recovered):
    by_index={r['index']:r for r in recovered['rows']}
    for old in prior['rows']:
        current=by_index[old['index']]
        for key,value in old.items():
            if key=='end_to_end':
                if current.get(key,[])[:len(value)]!=value:
                    raise AssertionError(('Saved repetitions changed',old['index']))
            elif current.get(key)!=value:
                raise AssertionError(('Checkpoint row changed',old['index'],key))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True)
    p.add_argument('--resume-queued',action='store_true')
    a=p.parse_args();root=a.campaign.resolve();state=root/'recovery.json'
    if state.exists() and not (a.resume_queued and json.loads(state.read_text())['status']=='queued'):
        raise FileExistsError(state)
    record=dict(status='queued',policy='Resume only process-level incomplete workers; preserve failed query attempts and all raw source files',jobs=[])
    save(state,record)
    wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
    try:
        while True:
            q=json.loads((root/'queue.json').read_text())
            if q['status']=='finished':break
            if q['status'] not in ('queued','running'):
                record['status']='blocked_by_campaign';save(state,record);return
            time.sleep(5)
        record['status']='running';save(state,record)
        env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/cardest-pycache')
        for mode in ('pk','pk_fk'):
            cohort=root/mode;manifest=json.loads((cohort/'campaign.json').read_text())
            for job in manifest['jobs']:
                prior=Path(job['result'])
                d=json.loads(prior.read_text()) if prior.exists() else None
                if d and d.get('stage')=='finished':continue
                precompleted=root/'recovery_precompleted.json'
                entries=json.loads(precompleted.read_text()) if precompleted.exists() else {}
                entry=entries.get('/'.join((mode,job['dataset'],job['method'])))
                if entry:
                    new=Path(entry['result']);recovered=json.loads(new.read_text())
                    if sha(prior)!=entry['prior_sha256'] or sha(new)!=entry['result_sha256']:
                        raise AssertionError('Precompleted recovery hash changed')
                    verify_preserved(d,recovered)
                    if recovered.get('stage')!='finished':raise AssertionError('Recovery incomplete')
                    job.setdefault('previous_attempts',[]).append(dict(result=str(prior),sha256=sha(prior),exit_code=job.get('exit_code')))
                    job.update(result=str(new),status='complete' if recovered['status']=='complete' else 'failed_or_partial',exit_code=0 if recovered['status']=='complete' else 1)
                    record['jobs'].append(dict(entry,status=job['status'],all_saved_rows_and_repetitions_preserved=True))
                    save(state,record);save(cohort/'campaign.json',manifest);report(cohort)
                    combined_report(root,Path(q['after_campaign']));continue
                target=root/'recovered'/mode/job['dataset']/job['method']
                target.mkdir(parents=True,exist_ok=False)
                command=[sys.executable,str(ROOT/'full_scale_benchmark/native_duckdb/indexed_worker.py'),
                         '--dataset',job['dataset'],'--method',job['method'],'--index-mode',mode,
                         '--library',manifest['library'],'--output',str(target)]
                if d and d.get('status')!='setup_failed':command+=['--resume-result',str(prior)]
                recovery=dict(index_mode=mode,dataset=job['dataset'],method=job['method'],
                              prior=str(prior),prior_sha256=sha(prior) if prior.exists() else None,status='running')
                record['jobs'].append(recovery);save(state,record)
                with (target/'worker.log').open('w') as log:
                    try:
                        with server(job['method'],target/'server.log'):
                            child=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
                    except Exception:
                        traceback.print_exc(file=log);child=subprocess.CompletedProcess(command,1)
                new=target/job['dataset']/job['method']/'result.json'
                if d and new.exists():
                    recovered=json.loads(new.read_text())
                    verify_preserved(d,recovered)
                    if sha(prior)!=recovery['prior_sha256']:
                        raise AssertionError('Original checkpoint modified')
                    recovery['all_saved_rows_and_repetitions_preserved']=True
                recovery.update(status='complete' if child.returncode==0 else 'failed_or_partial',exit_code=child.returncode,result=str(new))
                if new.exists() and json.loads(new.read_text()).get('stage')=='finished':
                    job.setdefault('previous_attempts',[]).append(dict(result=str(prior),sha256=recovery['prior_sha256'],exit_code=job.get('exit_code')))
                    job.update(result=str(new),status=recovery['status'],exit_code=child.returncode)
                    save(cohort/'campaign.json',manifest);report(cohort)
                    combined_report(root,Path(q['after_campaign']))
                save(state,record)
            with (cohort/'recovery_audit.log').open('w') as log:
                audit=subprocess.run([sys.executable,str(ROOT/'full_scale_benchmark/native_duckdb/audit_matrix.py'),'--input',str(cohort)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            save(cohort/'finalization.json',dict(status='passed' if audit.returncode==0 else 'needs_attention',recovery_audit=True))
        record['status']='finished' if all(j['status']=='complete' for j in record['jobs']) else 'needs_attention'
        save(state,record)
        combined_report(root,Path(q['after_campaign']))
    except BaseException:
        record.update(status='interrupted_or_failed',error=traceback.format_exc());save(state,record);raise
    finally:
        wake.terminate();wake.wait()


if __name__=='__main__':main()
