"""Continue existing indexed evidence: requested four families first, then others."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]
import psutil
from native_duckdb.run_matrix import save,sha,report
from native_duckdb.indexed_campaign import methods,combined_report
from native_duckdb.local_servers import server
from native_duckdb.recover_indexed import verify_preserved

FAMILIES={'conditional','factorjoin','factorjoin_stats100','factorjoin_job_sampling','duckdb','postgres'}


def schedule(priority):
    return [(mode,dataset,method) for dataset in ('stats','financial','imdb_full')
            for mode in ('pk','pk_fk') for method in methods(dataset)
            if (method in FAMILIES)==priority]


def publish_priority(root):
    document=json.loads((root/'comparison.json').read_text())
    document['rows']=[r for r in document['rows'] if r['method'] in FAMILIES]
    document['stage']='priority_families'
    save(root/'priority_summary.json',document)
    text=['# Priority E2E results: CC, FactorJoin variants, DuckDB, PostgreSQL','',
          document['protocol'],'',document['index_timing'],'',
          'CC speed-up = method/CC; >1 means CC faster. Index speed-up = no-index/indexed; >1 means indexed faster. All ratios use matching successful SQL/truth instances.','',
          '| Indexes | Dataset | Method | Coverage | Mean ms | Median ms | p95 ms | CC median speed-up | CC p95 speed-up | No-index/indexed total ratio |',
          '|---|---|---|---|---:|---:|---:|---:|---:|---:|']
    def fmt(x):return '—' if x is None else f'{x:.3f}'
    for r in document['rows']:
        cc=r.get('cc_comparison',{});idx=r.get('no_index_comparison',{})
        text.append(f"| {r['index_mode']} | {r['dataset']} | {r['method']} | {r['successful_queries']}/{r['total_queries']} | {fmt(r['e2e_mean_ms'])} | {fmt(r['e2e_median_ms'])} | {fmt(r['e2e_p95_ms'])} | {fmt(cc.get('median'))} | {fmt(cc.get('p95'))} | {fmt(idx.get('total_time_ratio'))} |")
    (root/'priority_report.md').write_text('\n'.join(text)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True)
    a=p.parse_args();root=a.campaign.resolve()
    handoff=json.loads((root/'priority_handoff.json').read_text())
    state=dict(status='waiting_for_current_worker',priority_methods=sorted(FAMILIES),
               stages=[dict(name='priority',total_jobs=len(schedule(True)),status='pending'),
                       dict(name='remaining',total_jobs=len(schedule(False)),status='pending')])
    save(root/'priority_schedule.json',state)
    wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
    try:
        def alive(pid):
            try:return psutil.Process(pid).status()!=psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:return False
        while any(alive(pid) for pid in handoff['active_worker_pids']):time.sleep(2)
        old=psutil.Process(handoff['old_driver_pid'])
        if 'indexed_campaign.py' not in ' '.join(old.cmdline()) or old.status()!=psutil.STATUS_STOPPED:
            raise AssertionError('Old dispatcher is not safely held')
        # No measured worker remains; remove only the obsolete waiting parent.
        old.kill()
        archived=root/'before_priority_reorder';archived.mkdir(exist_ok=False)
        for name in ('queue.json','recovery.json'):
            shutil.copy2(root/name,archived/name)
        plan=json.loads((root/'queue.json').read_text());baseline=Path(plan['after_campaign'])
        master=json.loads((baseline/'campaign.json').read_text())
        baseline_jobs={(j['dataset'],j['method']):j for j in master['jobs']}
        manifests={}
        for mode in ('pk','pk_fk'):
            cohort=root/mode;cohort.mkdir(exist_ok=True)
            if (cohort/'campaign.json').exists():
                shutil.copy2(cohort/'campaign.json',archived/(mode+'_campaign.json'))
                m=json.loads((cohort/'campaign.json').read_text())
            else:
                m=dict(status='running',protocol='native_duckdb_injection',index_mode=mode,
                       library=str(HERE/'native_duckdb/build/libduckdb.dylib'),
                       library_sha256=plan['library_sha256'],execution_repeats=3,jobs=[])
            manifests[mode]=m
            # The old parent was held while its worker completed; recover metadata.
            for job in m['jobs']:
                f=Path(job['result'])
                if f.exists():
                    d=json.loads(f.read_text())
                    if d.get('stage')=='finished':
                        job.update(status='complete' if d['status']=='complete' else 'failed_or_partial',
                                   exit_code=0 if d['status']=='complete' else 1)
            save(cohort/'campaign.json',m)
        # Adopt CC's already verified recovery before calculating any comparisons.
        pre=root/'recovery_precompleted.json'
        if pre.exists():
            for key,entry in json.loads(pre.read_text()).items():
                mode,ds,method=key.split('/')
                job=next(j for j in manifests[mode]['jobs'] if (j['dataset'],j['method'])==(ds,method))
                prior=Path(job['result']);new=Path(entry['result'])
                if sha(prior)!=entry['prior_sha256'] or sha(new)!=entry['result_sha256']:
                    raise AssertionError('Recovery evidence changed')
                verify_preserved(json.loads(prior.read_text()),json.loads(new.read_text()))
                job.setdefault('previous_attempts',[]).append(dict(result=str(prior),sha256=sha(prior),exit_code=job.get('exit_code')))
                job.update(result=str(new),status='complete',exit_code=0)
                save(root/mode/'campaign.json',manifests[mode])
        plan.update(order=['priority_families_all_datasets_both_indexes','remaining_methods'],
                    priority_driver_pid=os.getpid(),reorder_utc=datetime.now(timezone.utc).isoformat())
        save(root/'queue.json',plan)
        env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/cardest-pycache')
        def checkpoint(mode):
            save(root/mode/'campaign.json',manifests[mode]);report(root/mode)
            combined_report(root,baseline);publish_priority(root)
        for mode in manifests:checkpoint(mode)
        state['status']='running'
        for number,priority in enumerate((True,False)):
            stage=state['stages'][number];stage.update(status='running',started_utc=datetime.now(timezone.utc).isoformat(),completed_jobs=0)
            save(root/'priority_schedule.json',state)
            for mode,dataset,method in schedule(priority):
                manifest=manifests[mode];cohort=root/mode
                prior=next((j for j in manifest['jobs'] if (j['dataset'],j['method'])==(dataset,method)),None)
                d=json.loads(Path(prior['result']).read_text()) if prior and Path(prior['result']).exists() else None
                if d and d.get('stage')=='finished':
                    stage['completed_jobs']+=1;save(root/'priority_schedule.json',state);continue
                # New attempts are isolated; never overwrite a saved partial worker.
                output=root/'priority_attempts'/mode if prior else cohort
                output.mkdir(parents=True,exist_ok=True)
                command=[sys.executable,str(HERE/'native_duckdb/indexed_worker.py'),'--dataset',dataset,'--method',method,
                         '--index-mode',mode,'--library',manifest['library'],'--output',str(output)]
                if d and d.get('status')!='setup_failed':command+=['--resume-result',prior['result']]
                ref=baseline_jobs[(dataset,method)]
                job=dict(dataset=dataset,method=method,status='running',command=command,
                         result=str(output/dataset/method/'result.json'),historical_reference=ref.get('historical_reference'),
                         no_index_result=ref['result'],no_index_result_sha256=sha(ref['result']))
                if prior:
                    job['previous_attempts']=[dict(result=prior['result'],sha256=sha(prior['result']))]
                    manifest['jobs'][manifest['jobs'].index(prior)]=job
                else:manifest['jobs'].append(job)
                state['active_job']=dict(index_mode=mode,dataset=dataset,method=method)
                save(root/'priority_schedule.json',state);checkpoint(mode);tick=time.perf_counter()
                with (output/f'{dataset}_{method}_priority.log').open('w') as log:
                    try:
                        with server(method,output/f'{dataset}_{method}_priority_server.log'):
                            child=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
                    except Exception:
                        traceback.print_exc(file=log);child=subprocess.CompletedProcess(command,1)
                if d and Path(job['result']).exists():
                    verify_preserved(d,json.loads(Path(job['result']).read_text()))
                job.update(status='complete' if child.returncode==0 else 'failed_or_partial',
                           exit_code=child.returncode,wall_seconds=time.perf_counter()-tick)
                checkpoint(mode);stage['completed_jobs']+=1;save(root/'priority_schedule.json',state)
                print(stage['name'],mode,dataset,method,job['status'],flush=True)
            stage.update(status='finished_with_explicit_coverage',completed_utc=datetime.now(timezone.utc).isoformat())
            save(root/'priority_schedule.json',state)
            if priority:
                snapshot=root/'priority_stage_complete';snapshot.mkdir()
                for name in ('priority_report.md','priority_summary.json','priority_schedule.json'):
                    shutil.copy2(root/name,snapshot/name)
        for mode,m in manifests.items():
            m['status']='complete_with_explicit_coverage';checkpoint(mode)
            with (root/mode/'priority_audit.log').open('w') as log:
                audit=subprocess.run([sys.executable,str(HERE/'native_duckdb/audit_matrix.py'),'--input',str(root/mode)],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            save(root/mode/'finalization.json',dict(status='passed' if audit.returncode==0 else 'needs_attention'))
        for path,digest in plan['baseline_result_hashes'].items():
            if sha(path)!=digest:raise AssertionError(('Baseline changed',path))
        if sha(Path(plan['after_retry']))!=plan['retry_result_sha256']:raise AssertionError('Retry evidence changed')
        plan.update(status='finished',baseline_results_preserved=True,completed_utc=datetime.now(timezone.utc).isoformat())
        save(root/'queue.json',plan);combined_report(root,baseline);publish_priority(root)
        state['status']='finished';state.pop('active_job',None);save(root/'priority_schedule.json',state)
    except BaseException:
        state.update(status='failed',error=traceback.format_exc());save(root/'priority_schedule.json',state);raise
    finally:
        wake.terminate();wake.wait()


if __name__=='__main__':main()
