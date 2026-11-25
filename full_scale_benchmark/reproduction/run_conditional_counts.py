"""Serial, matched-configuration IMDb runs for conditional counts vs sampling."""
import argparse,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
a.output=a.output.resolve();a.output.mkdir(parents=True,exist_ok=True)
records=[]
for strategy in ('conditional','block','workload_block'):
    command=[sys.executable,str(ROOT/'full_scale_benchmark/run_one.py'),'imdb_full','ours','--output',str(a.output/strategy),'--sampling-strategy',strategy,'--partition-strategy','degree_preserved','--rows-per-table','8192','--preprocess-repeats','0','--execution-repeats','3','--query-timeout','60']
    record=dict(strategy=strategy,command=command,status='running');records.append(record)
    (a.output/'jobs.json').write_text(json.dumps(records,indent=2)+'\n');start=time.perf_counter()
    print('START',strategy,flush=True)
    with (a.output/(strategy+'.log')).open('w') as log:
        c=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,PYTHONHASHSEED='0'))
    record.update(status='complete' if not c.returncode else 'failed',exit_code=c.returncode,wall_seconds=time.perf_counter()-start)
    (a.output/'jobs.json').write_text(json.dumps(records,indent=2)+'\n');print('END',strategy,record,flush=True)
    if c.returncode:raise SystemExit(c.returncode)
