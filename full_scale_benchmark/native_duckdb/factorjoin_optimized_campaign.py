"""An exclusive optimized FactorJoin stage after priority, before other baselines."""
import argparse
from datetime import datetime,timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'


def save(path,value):
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temp.replace(path)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent-campaign',type=Path,required=True)
    a=p.parse_args();parent=a.parent_campaign.resolve()
    request=parent/'factorjoin_optimized_queue.json'
    state=json.loads(request.read_text());output=Path(state['output'])
    if state['status']!='queued':raise ValueError('Expected a fresh queued supplement')
    if output.exists():raise FileExistsError(output)
    state['watcher_pid']=os.getpid();save(request,state)
    wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
    try:
        # This loop imports only standard-library modules and performs no model,
        # validation, database or benchmark work while the priority stage runs.
        while True:
            coord=HERE/'results/skew2_coordination_20261126.json'
            held=coord.exists() and json.loads(coord.read_text())['status'] in ('waiting_for_active_worker_boundary','held_at_safe_boundary')
            gate=parent/'factorjoin_optimized_gate.json'
            if not held and (parent/'priority_stage_complete/priority_schedule.json').exists() and gate.exists():
                marker=json.loads(gate.read_text())
                if marker['status']=='held_before_loading':break
            time.sleep(5)
        with (HERE/'results/benchmark_machine.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            output.mkdir()
            sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
            from native_duckdb.local_servers import server
            from native_duckdb.run_matrix import sha
            state.update(status='running',started_utc=datetime.now(timezone.utc).isoformat(),
                         priority_snapshot=str(parent/'priority_stage_complete'),gate=marker,jobs=[],preparation=[])
            save(request,state)
            # Pin all original and completed priority evidence. New attempts are
            # separate; no preexisting result JSON is used as an output path.
            preserved={}
            for mode in ('pk','pk_fk'):
                for job in json.loads((parent/mode/'campaign.json').read_text())['jobs']:
                    f=Path(job['result'])
                    if f.exists():preserved[str(f)]=sha(f)
            no_index=Path(json.loads((parent/'queue.json').read_text())['after_campaign'])
            for job in json.loads((no_index/'campaign.json').read_text())['jobs']:
                preserved[job['result']]=sha(job['result'])
            save(output/'preserved_results.json',preserved)
            env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/cardest-pycache')
            worker=HERE/'native_duckdb/factorjoin_optimized_worker.py'
            def run(command,log_path):
                with log_path.open('w') as log:
                    return subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
            state['active_job']=dict(phase='regression_tests');save(request,state)
            code=run([sys.executable,'-m','unittest','discover','-s',str(HERE/'reproduction'),'-p','test_factorjoin*.py','-v'],output/'regression_tests.log')
            if code:raise RuntimeError('FactorJoin regression tests failed; measurements were not started')
            for dataset in ('stats','financial','imdb_full'):
                artifact=output/'artifacts'/dataset
                artifact.parent.mkdir(exist_ok=True)
                log_dir=output/dataset;log_dir.mkdir()
                state['active_job']=dict(dataset=dataset,phase='prepare');save(request,state)
                service='postgres' if dataset=='imdb_full' else 'factorjoin'
                with server(service,log_dir/'server.log'):
                    prepare_command=[sys.executable,str(worker),'--phase','prepare','--dataset',dataset,'--artifact',str(artifact),'--output',str(log_dir)]
                    code=run(prepare_command,log_dir/'prepare.log')
                    prep=dict(dataset=dataset,artifact=str(artifact),prepare_exit_code=code)
                    state['preparation'].append(prep);save(request,state)
                    if code:raise RuntimeError(('Optimized preparation failed',dataset,str(log_dir/'prepare.log')))
                    state['active_job']=dict(dataset=dataset,phase='validate');save(request,state)
                    validation=log_dir/'validation'
                    code=run([sys.executable,str(worker),'--phase','validate','--dataset',dataset,'--artifact',str(artifact),'--output',str(validation)],log_dir/'validate.log')
                    prep.update(validation_exit_code=code,validation=str(validation/'validation.json'));save(request,state)
                    if code:raise RuntimeError(('Optimized parity validation failed',dataset,str(log_dir/'validate.log')))
                    for mode in ('none','pk','pk_fk'):
                        destination=output/mode
                        command=[sys.executable,str(worker),'--phase','run','--dataset',dataset,'--artifact',str(artifact),'--output',str(destination),'--index-mode',mode]
                        job=dict(dataset=dataset,index_mode=mode,method='factorjoin_optimized',status='running',
                                 result=str(destination/dataset/'factorjoin_optimized/result.json'),command=command)
                        state['jobs'].append(job);state['active_job']=dict(dataset=dataset,index_mode=mode,phase='e2e');save(request,state)
                        tick=time.perf_counter();code=run(command,log_dir/(mode+'.log'))
                        job.update(status='complete' if code==0 else 'failed_or_partial',exit_code=code,wall_seconds=time.perf_counter()-tick)
                        save(request,state)
                        from native_duckdb.factorjoin_optimized_report import report
                        report(output,parent,state)
            for path,digest in preserved.items():
                if sha(path)!=digest:raise AssertionError(('Existing evidence changed',path))
            state.update(status='finished',preserved_existing_results=True,completed_utc=datetime.now(timezone.utc).isoformat())
            state.pop('active_job',None)
            from native_duckdb.factorjoin_optimized_report import report
            report(output,parent,state)
            # Publish terminal state only AFTER releasing the machine lock;
            # indexed workers use this state to leave their pre-loading gate.
        save(request,state)
    except BaseException:
        state.update(status='failed',error=traceback.format_exc());save(request,state)
        raise
    finally:
        wake.terminate();wake.wait()


if __name__=='__main__':main()
