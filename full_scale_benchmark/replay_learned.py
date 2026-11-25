"""Repeat fresh online calls/execution using saved, verified learned models.

Training metrics are attributed to their source run; predictions are recomputed.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from common import DATASETS

here=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--datasets',nargs='+',choices=DATASETS,default=list(DATASETS))
p.add_argument('--methods',nargs='+',choices=('bayescard','deepdb','lpbound'),default=['bayescard','deepdb']);p.add_argument('--allow-inference-policy-change',action='store_true')
p.add_argument('--output',required=True);p.add_argument('--job-timeout',type=float,default=600)
a=p.parse_args();out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=True)
roots=json.loads((here/'results/report_inputs.json').read_text())
manifest=[]
for dataset in a.datasets:
    for method in a.methods:
        source=None
        for root in roots:
            candidate=here/'results'/root/dataset/method/'result.json'
            if not candidate.exists():continue
            record=json.loads(candidate.read_text())
            state=Path(record.get('inference_state_path',str(candidate.parent/('lpdata/duckdb/local_benchmark_duckdb.db' if method=='lpbound' else 'inference_state.pkl'))))
            if state.exists() and record['metrics'].get('preprocessing_seconds') is not None:source=candidate
        if source is None:
            manifest.append(dict(dataset=dataset,method=method,status='no_saved_model'))
            (out/'jobs.json').write_text(json.dumps(manifest,indent=2)+'\n');continue
        log=out/(dataset+'_'+method+'.log')
        if log.exists():raise FileExistsError(log)
        command=[sys.executable,str(here/'run_one.py'),dataset,method,'--output',str(out),
                 '--reuse-result',str(source),'--query-timeout','15','--execution-repeats','3']
        if a.allow_inference_policy_change:command.append('--allow-inference-policy-change')
        print('REPLAY',dataset,method,source,flush=True)
        with log.open('w') as stream:
            child=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,
                                   start_new_session=True,env=dict(os.environ,PYTHONHASHSEED='0'))
            try:status=child.wait(timeout=a.job_timeout)
            except subprocess.TimeoutExpired:
                if os.name=='posix':os.killpg(child.pid,signal.SIGKILL)
                else:subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],check=False)
                child.wait();status='timeout'
        manifest.append(dict(dataset=dataset,method=method,source=str(source),command=command,status=status,log=str(log)))
        (out/'jobs.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(out)
