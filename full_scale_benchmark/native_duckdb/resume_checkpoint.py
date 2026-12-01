"""Resume immutable native E2E evidence in a fresh cohort, without replaying completed work."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone

from run_matrix import ROOT, HERE, METHODS, report, save, sha
from local_servers import server


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();a.output=a.output.resolve();a.checkpoint=a.checkpoint.resolve()
    frozen=json.loads((a.checkpoint/'checkpoint.json').read_text())
    for row in frozen['results']:
        if sha(ROOT/row['snapshot'])!=row['sha256']:raise ValueError(('Checkpoint changed',row['snapshot']))
    for name,digest in frozen.get('saved_result_hashes',{}).items():
        if sha(a.checkpoint/name)!=digest:raise ValueError(('Checkpoint changed',name))
    library=HERE/'native_duckdb/build/libduckdb.dylib'
    build=json.loads((a.checkpoint/'integration/build/build_manifest.json').read_text())
    if sha(library)!=build['library_sha256']:raise ValueError('Native engine changed')
    a.output.mkdir(parents=True,exist_ok=False)
    os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY']=str(library)
    os.environ['PYTHONPYCACHEPREFIX']='/tmp/cardest-pycache'
    os.environ['PYTHONHASHSEED']='0'
    campaign_path=a.checkpoint/'stopped_campaign.json'
    if not campaign_path.exists():campaign_path=a.checkpoint/'native_duckdb_matrix_20261125/campaign.json'
    old=json.loads(campaign_path.read_text())
    imported={(j['dataset'],j['method']):dict(j) for j in old['jobs']}
    for (dataset,method),job in imported.items():
        source=Path(job['result'])
        candidates=[a.checkpoint/source.relative_to(HERE/'results'),a.checkpoint/'imported_results'/dataset/method/'result.json']
        frozen_path=next((p for p in candidates if p.exists()),None)
        if frozen_path is None:raise FileNotFoundError(('No frozen result',dataset,method))
        job['result']=str(frozen_path)
    for name in ('native_duckdb_job_20261125','native_duckdb_job_additional_20261125'):
        cohort=a.checkpoint/name
        for j in json.loads((cohort/'jobs.json').read_text())['jobs']:
            paths=list((cohort/j['method']).glob('imdb_full/*/result.json'))
            if paths:imported.setdefault(('imdb_full',j['method']),dict(j,result=str(paths[0])))
    selection=json.loads((ROOT/'output/pdf/vldb_paper/conditional_paper_sources.json').read_text())
    manifest=dict(status='running',protocol='native_duckdb_injection',library=str(library),library_sha256=sha(library),execution_repeats=3,
        checkpoint=str(a.checkpoint),checkpoint_sha256=sha(a.checkpoint/'checkpoint.json'),jobs=[],unavailable_methods=['flat','sumrdf'])
    def checkpoint():
        save(a.output/'campaign.json',manifest);report(a.output)
    checkpoint()
    wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
    try:
        for dataset in ('stats','financial','imdb_full'):
            methods=METHODS+(['factorjoin_stats100'] if dataset=='stats' else ['deepdb_python','factorjoin_job_sampling'] if dataset=='imdb_full' else [])
            for method in methods:
                prior=imported.get((dataset,method));prior_path=Path(prior['result']) if prior else None
                prior_data=json.loads(prior_path.read_text()) if prior_path and prior_path.exists() else None
                reference=selection[dataset]['sources'].get('deepdb_interpreted' if method=='deepdb_python' else method,{}).get('source')
                special={'serial_voptimal':f'serial_voptimal_baseline_20261124/{dataset}/ours/result.json','postgres':f'postgres_native_fixed_20261125/{dataset}/postgres/result.json','tkhist':f'tkhist_authorpaths_20261123/{dataset}/tkhist/result.json','factorjoin_stats100':'factorjoin_paper_pipeline_20261125/stats/result.json','factorjoin_job_sampling':'factorjoin_paper_pipeline_native_20261125/imdb_full/result.json'}
                if method in special:reference=str(HERE/'results'/special[method])
                finished=prior_data and prior_data.get('stage')=='finished'
                repair=dataset=='imdb_full' and method in ('bayescard','deepdb','deepdb_python') and prior_data.get('status')!='complete' if prior_data else False
                if finished and not repair:
                    manifest['jobs'].append(dict(dataset=dataset,method=method,status='imported_checkpoint',result=str(prior_path),result_sha256=sha(prior_path),historical_reference=reference));checkpoint();continue
                target=a.output/dataset/method/'result.json'
                command=[sys.executable,str(HERE/'native_duckdb/run_matrix.py'),'--worker','--dataset',dataset,'--method',method,'--library',str(library),'--output',str(a.output),'--execution-repeats','3','--query-timeout','60']
                if prior_data and not finished:command+=['--resume-result',str(prior_path)]
                job=dict(dataset=dataset,method=method,status='running',command=command,result=str(target),historical_reference=reference)
                if prior_data:job['previous_attempts']=[dict(result=str(prior_path),sha256=sha(prior_path))]
                manifest['jobs'].append(job);checkpoint();tick=time.perf_counter()
                with (a.output/f'{dataset}_{method}.log').open('w') as log:
                    try:
                        with server(method,a.output/f'{dataset}_{method}_server.log'):
                            child=subprocess.run(command,cwd=ROOT,env=os.environ,stdout=log,stderr=subprocess.STDOUT)
                    except Exception:
                        traceback.print_exc(file=log);child=subprocess.CompletedProcess(command,1)
                job.update(status='complete' if child.returncode==0 else 'failed_or_partial',exit_code=child.returncode,wall_seconds=time.perf_counter()-tick)
                checkpoint();print(dataset,method,job['status'],flush=True)
        manifest['status']='complete_with_explicit_coverage';checkpoint()
        with (a.output/'audit.log').open('w') as log:
            audit=subprocess.run([sys.executable,str(HERE/'native_duckdb/audit_matrix.py'),'--input',str(a.output)],stdout=log,stderr=subprocess.STDOUT)
        save(a.output/'finalization.json',dict(status='passed' if audit.returncode==0 else 'needs_attention',completed_utc=datetime.now(timezone.utc).isoformat()))
    finally:
        wake.terminate();wake.wait()


if __name__=='__main__':main()
