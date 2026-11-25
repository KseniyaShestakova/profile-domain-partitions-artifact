"""Serial fresh IMDb comparison after original FactorJoin CLI training finishes."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
from repro_paths import executable, configure
configure()
HERE=Path(__file__).resolve().parent


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--factorjoin-artifact',type=Path,required=True)
    p.add_argument('--lpbound-artifact',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    fj=args.factorjoin_artifact.resolve();lp=args.lpbound_artifact.resolve()
    record=dict(status='waiting_for_factorjoin',jobs=[])
    path=out/'jobs.json'
    def save():path.write_text(json.dumps(record,indent=2)+'\n')
    save()
    while True:
        m=json.loads((fj/'manifest.json').read_text())
        if m['stages'][-1]['status']=='failed':raise RuntimeError('FactorJoin stage failed')
        if any(s['name']=='infer' and s['status']=='exited_successfully' for s in m['stages']):break
        time.sleep(5)
    py=sys.executable;lp_py=executable('statistics_python')
    jobs=[
        ('lpbound_build',[lp_py,str(HERE/'prepare_lpbound_imdb.py'),'--output',str(lp)]),
        ('ours',[py,str(HERE.parent/'run_one.py'),'imdb_full','ours','--output',str(out),
                 '--sampling-strategy','block','--partition-strategy','degree_preserved','--rows-per-table','8192',
                 '--preprocess-repeats','0','--execution-repeats','3','--query-timeout','60']),
        ('factorjoin',[py,str(HERE/'factorjoin_imdb.py'),'--artifact',str(fj),'--output',str(out),'--execution-repeats','3']),
        ('lpbound',[py,str(HERE/'lpbound_common.py'),'--dataset','imdb_full','--artifact',str(lp),'--output',str(out),'--execution-repeats','3']),
        ('lpbound_native_validation',[lp_py,str(HERE/'lpbound_native_check.py'),str(lp),'--benchmark','joblight','--normalize-directions'])]
    record['status']='running';save()
    for name,command in jobs:
        job=dict(name=name,command=command,status='running');record['jobs'].append(job);save()
        print('START',name,flush=True);tick=time.perf_counter()
        with (out/(name+'.log')).open('w') as log:
            child=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,cwd=ROOT,env=dict(os.environ,PYTHONHASHSEED="0"))
        job.update(status='complete' if child.returncode==0 else 'failed',exit_code=child.returncode,wall_seconds=time.perf_counter()-tick);save()
        print('END',name,job['status'],flush=True)
        if child.returncode:
            record['status']='failed';save();raise SystemExit(child.returncode)
    record['status']='complete';save()


if __name__=='__main__':main()
