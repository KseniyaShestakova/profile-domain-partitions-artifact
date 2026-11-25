"""Run dataset/method jobs serially in fresh processes and preserve every failure."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import signal
import sys
from common import DATASETS,METHODS

p=argparse.ArgumentParser()
p.add_argument('--datasets',nargs='+',choices=DATASETS,default=list(DATASETS))
p.add_argument('--methods',nargs='+',choices=METHODS,default=list(METHODS))
p.add_argument('--output',default='full_scale_benchmark/results/'+datetime.now().strftime('%Y%m%d_%H%M%S'))
p.add_argument('--job-timeout',type=float,default=3600)
args,extra=p.parse_known_args();out=Path(args.output).resolve();out.mkdir(parents=True,exist_ok=True)
manifest=[]
for dataset in args.datasets:
    for method in args.methods:
        log=out/(dataset+'_'+method+'.log')
        if log.exists():raise FileExistsError(log)
        command=[sys.executable,str(Path(__file__).with_name('run_one.py')),dataset,method,'--output',str(out),*extra]
        print('RUN',dataset,method,flush=True)
        with log.open('w') as stream:
            child=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,
                                   start_new_session=True,env=dict(os.environ,PYTHONHASHSEED='0'))
            try:status=child.wait(timeout=args.job_timeout)
            except subprocess.TimeoutExpired:
                # Also terminate native/JVM children owned by this job.
                if os.name=='posix':os.killpg(child.pid,signal.SIGKILL)
                else:subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],check=False)
                child.wait();status='timeout' 
        manifest.append(dict(dataset=dataset,method=method,command=command,status=status,log=str(log)))
        (out/'jobs.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(out)
