"""Run explicitly queued failed-job repairs between stages under the outer lock."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from protocol import ROOT,HERE,save,sha,validate_result


def run(manifest,output):
    output=Path(output).resolve()
    config_path=ROOT.parent/'ce-control/pending-experiment-repairs.json'
    if output!=ROOT/'server_runs/full' or os.environ.get('CARDEST_REPAIR_ACTIVE')=='1' or not config_path.exists():return
    config=json.loads(config_path.read_text())
    if not config.get('enabled'):return
    from recipes import stages
    from runner import report
    results=[]
    for job_id in config['job_ids']:
        job=next(j for j in manifest['jobs'] if j['id']==job_id)
        if job['method']!='lpbound':raise ValueError('This repair queue only permits LpBound jobs')
        state_path=output/job_id/'status.json';prior=json.loads(state_path.read_text())
        if prior['status'] in ('complete','complete_with_query_failures'):
            results.append(dict(job=job_id,status='already_complete'));continue
        if prior['status']!='failed':raise ValueError('Repair target is not a failed job: '+job_id)
        home=state_path.parent;attempt=home/('attempt-%03d'%(len(list(home.glob('attempt-*')))+1));attempt.mkdir()
        save(attempt/'prior_status.json',prior);save(attempt/'job.json',job)
        record=dict(status='running',attempt=str(attempt.relative_to(output)),limit=0,stages=[],repair=config['reason'])
        save(state_path,record);save(ROOT.parent/'ce-control/experiment-repair-status.json',dict(status='running',job=job_id))
        started=time.monotonic();print('REPAIR START',job_id,flush=True)
        try:
            commands,extra=stages(job,attempt)
            env=dict(os.environ,**extra);env['CARDEST_REPAIR_ACTIVE']='1';env['CARDEST_NATIVE_LIMIT']='0'
            env['CARDEST_REPRO_CONFIG']=str(ROOT/'.server/reproduction.json')
            env.pop('CARDEST_NATIVE_COMPLETION_SPEC',None);env.pop('CARDEST_NATIVE_RETRY_SPEC',None)
            for index,command in enumerate(commands):
                wrapped=[command[0],str(HERE/'worker.py'),'--job',str(attempt/'job.json'),'--attempt',str(attempt),*command[1:]]
                with (attempt/('stage-%02d.log'%index)).open('w') as log:
                    completed=subprocess.run(wrapped,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=43200)
                record['stages'].append(dict(argv=wrapped,exit_code=completed.returncode));save(state_path,record)
                if completed.returncode:raise RuntimeError('Repair stage failed; inspect stage log')
            result=attempt/'measurement/result.json';data=json.loads(result.read_text())
            issues=validate_result(data,manifest['datasets'][job['dataset']]['queries'])
            record.update(status='complete_with_query_failures' if issues else 'complete',issues=issues,
                result=str(result.relative_to(output)),result_sha256=sha(result))
        except Exception as error:record.update(status='failed',error=repr(error))
        finally:
            record['wall_seconds']=time.monotonic()-started;save(state_path,record)
        results.append(dict(job=job_id,status=record['status']));report(manifest,output)
        print('REPAIR END',job_id,record['status'],flush=True)
    config.update(enabled=False,results=results);save(config_path,config)
    save(ROOT.parent/'ce-control/experiment-repair-status.json',dict(status='complete' if all(r['status']!='failed' for r in results) else 'failed',results=results))
