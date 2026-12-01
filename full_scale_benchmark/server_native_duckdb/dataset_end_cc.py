"""Fresh CC timing controls at dataset boundaries, under the campaign's lock."""
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

from protocol import ROOT, HERE, save, sha, validate_result
from reporting import phase_median, timing_rows, censored, POLICY

TERMINAL = ('complete', 'complete_with_query_failures', 'failed')


def finished_datasets(manifest, output, completed_job=None):
    ready=[]
    for dataset in dict.fromkeys(j['dataset'] for j in manifest['jobs']):
        jobs=[j for j in manifest['jobs'] if j['dataset']==dataset]
        if all(j['id']==completed_job or ((output/j['id']/'status.json').is_file() and
               json.loads((output/j['id']/'status.json').read_text())['status'] in TERMINAL) for j in jobs):
            ready.append(dataset)
    return ready


def summarize(manifest, output, controls):
    rows=[]
    for dataset in manifest['datasets']:
        state=controls/dataset/'status.json'
        if not state.exists():continue
        item=json.loads(state.read_text());item=dict(dataset=dataset,**item)
        if item.get('result'):
            result=controls/item['result'];assert sha(result)==item['result_sha256']
            data=json.loads(result.read_text())
            good=timing_rows(data)
            item.update(queries=len(data['rows']),timing_queries=len(good),censored_queries=sum(censored(r) for r in good.values()),
                successful_queries=sum(all(s['status']=='ok' for s in r['warmups']+r['end_to_end']) for r in good.values()))
            for field,label in [('execution_seconds','execution'),('total_seconds','e2e')]:
                values=[phase_median(r,field)*1000 for r in good.values()]
                item[label+'_mean_ms']=statistics.mean(values) if values else None
                item[label+'_median_ms']=statistics.median(values) if values else None
            baseline_state=output/(dataset+'__conditional')/'status.json'
            if baseline_state.exists():
                baseline=json.loads(baseline_state.read_text())
                if baseline.get('result'):
                    source=output/baseline['result'];assert sha(source)==baseline['result_sha256']
                    old=json.loads(source.read_text());pairs=[]
                    for r in old['rows']:
                        if r['index'] not in good or phase_median(r,'total_seconds') is None:continue
                        new=good[r['index']];assert (r['sql'],r['truth'])==(new['sql'],new['truth'])
                        a=phase_median(r,'total_seconds')
                        b=phase_median(new,'total_seconds');pairs.append((a,b))
                    item['initial_cc_comparison']=dict(source=str(source),source_sha256=baseline['result_sha256'],
                        pairs=len(pairs),end_over_initial_total=sum(b for a,b in pairs)/sum(a for a,b in pairs) if pairs else None,
                        end_over_initial_geomean=math.exp(statistics.mean(math.log(b/a) for a,b in pairs)) if pairs else None)
        rows.append(item)
    save(controls/'summary.json',dict(rows=rows,policy='Separate end-of-dataset CC controls; original headline results retained. '+POLICY))
    lines=['# End-of-dataset CC reruns','','Fresh models; one untimed warmup and three timed repetitions; one thread; PK+FK; 120-second timeout.',
           'Original CC results remain separate. '+POLICY,'',
           '| Dataset | Status | Coverage | Mean execution ms | Mean E2E ms |','|---|---|---:|---:|---:|']
    for row in rows:
        lines.append('| %s | %s | %s/%s | %s | %s |'%(row['dataset'],row['status'],row.get('successful_queries',0),row.get('queries','?'),row.get('execution_mean_ms','—'),row.get('e2e_mean_ms','—')))
    (controls/'report.md').write_text('\n'.join(lines)+'\n')


def run_pending(manifest, output, completed_job=None):
    output=Path(output).resolve()
    if output!=ROOT/'server_runs/full' or os.environ.get('CARDEST_DATASET_END_CC_ACTIVE')=='1':return
    controls=ROOT/'server_runs/dataset_end_cc'
    controls.mkdir(exist_ok=True)
    for dataset in finished_datasets(manifest,output,completed_job):
        home=controls/dataset;state=home/'status.json'
        if state.exists():
            prior=json.loads(state.read_text())
            if prior['status'] in TERMINAL:continue
            raise RuntimeError('An end-of-dataset CC control is already marked running: '+dataset)
        attempt=home/'attempt-001';attempt.mkdir(parents=True)
        job=next(dict(j) for j in manifest['jobs'] if j['dataset']==dataset and j['method']=='conditional')
        job['campaign_role']='dataset_end_cc'
        save(attempt/'job.json',job)
        record=dict(status='running',role='dataset_end_cc',timeout_seconds=120,exclusive_machine=True,
                    triggered_after_job=completed_job,attempt=str(attempt.relative_to(controls)))
        save(state,record);started=time.monotonic()
        print('DATASET-END CC START',dataset,flush=True)
        try:
            env=dict(os.environ,CARDEST_DATASET_END_CC_ACTIVE='1',CARDEST_NATIVE_LIMIT='0',
                     CARDEST_REPRO_CONFIG=str(ROOT/'.server/reproduction.json'))
            env.pop('CARDEST_NATIVE_RETRY_SPEC',None)
            command=[sys.executable,str(HERE/'worker.py'),'--job',str(attempt/'job.json'),
                     '--attempt',str(attempt),str(HERE/'direct.py'),dataset,'conditional']
            with (attempt/'measurement.log').open('w') as log:
                subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=43200)
            result=attempt/'measurement/result.json';data=json.loads(result.read_text())
            issues=validate_result(data,manifest['datasets'][dataset]['queries'])
            record.update(status='complete_with_query_failures' if issues else 'complete',
                issues=issues,result=str(result.relative_to(controls)),result_sha256=sha(result))
        except Exception as error:
            record.update(status='failed',error=repr(error))
        finally:
            record['wall_seconds']=time.monotonic()-started;save(state,record)
        summarize(manifest,output,controls)
        print('DATASET-END CC END',dataset,record['status'],flush=True)


def worker_boundary(job,manifest,attempt,finished=False):
    """Caller is the sole measurement worker, whose parent holds the machine lock."""
    if os.environ.get('CARDEST_DATASET_END_CC_ACTIVE')=='1':return
    output=Path(attempt).resolve().parent.parent
    from pending_repairs import run
    run(manifest,output)
    run_pending(manifest,output,job['id'] if finished else None)
