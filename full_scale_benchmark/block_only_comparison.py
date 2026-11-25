"""Run the C++ block-only configuration through the shared E2E benchmark."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from partition_ablation import DATASETS

HERE = Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    args=parser.parse_args();root=Path(args.output).resolve()
    root.mkdir(parents=True,exist_ok=True)
    manifest=root/'manifest.json'
    if manifest.exists():raise FileExistsError(manifest)
    jobs=[]
    for dataset in DATASETS:
        command=[sys.executable,str(HERE/'run_one.py'),dataset,'ours','--output',str(root),
                 '--partition-strategy','degree_preserved','--sampling-strategy','block',
                 '--seed','17','--preprocess-repeats','0','--repeats','3',
                 '--execution-repeats','1','--query-timeout','60']
        job=dict(dataset=dataset,command=command,status='running');jobs.append(job)
        manifest.write_text(json.dumps(jobs,indent=2)+'\n')
        print('START',dataset,flush=True);tick=time.perf_counter()
        with (root/(dataset+'.log')).open('w') as stream:
            child=subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT)
        job.update(status='finished',returncode=child.returncode,seconds=time.perf_counter()-tick)
        manifest.write_text(json.dumps(jobs,indent=2)+'\n')
        print('END',dataset,child.returncode,flush=True)
    return int(any(j['returncode'] for j in jobs))


if __name__=='__main__':main()
