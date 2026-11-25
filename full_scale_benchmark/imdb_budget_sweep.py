"""Full IMDb/JOB-light: fixed partitions, larger block-only row samples."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
CONFIGS=[('cap8192',8192,False),('cap10240',10240,False),('cap12288',12288,False),
         ('cap16384',16384,False),('adaptive12288',12288,True),('adaptive16384',16384,True)]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    args=parser.parse_args();root=Path(args.output).resolve();root.mkdir(parents=True,exist_ok=True)
    manifest=root/'manifest.json'
    if manifest.exists():raise FileExistsError(manifest)
    populations=json.loads((ROOT/'imdb_full_study/source_manifest.json').read_text())['tables']
    large=sorted(t for t,m in populations.items() if m['rows']>4_000_000)
    (root/'protocol.json').write_text(json.dumps(dict(dataset='imdb_full',partition='degree_preserved',
        sampling='block',blocks=64,seeds=[17,23,41],adaptive_threshold_rows=4_000_000,
        adaptive_large_tables=large,source_rows={t:m['rows'] for t,m in populations.items()},
        execution_seed=17,execution_repeats=1,ce_repeats=3),indent=2)+'\n')
    jobs=[]
    for seed in (17,23,41):
        for name,cap,adaptive in CONFIGS:
            output=root/name/str(seed)
            command=[sys.executable,str(HERE/'run_one.py'),'imdb_full','ours','--output',str(output),
                     '--partition-strategy','degree_preserved','--sampling-strategy','block',
                     '--rows-per-table',str(8192 if adaptive else cap),'--seed',str(seed),
                     '--preprocess-repeats','0','--repeats','3','--execution-repeats','1','--query-timeout','60']
            if adaptive:
                for table in large:command+=['--table-sample-rows',f'{table}={cap}']
            if seed!=17:command+=['--skip-execution']
            job=dict(configuration=name,seed=seed,command=command,status='running');jobs.append(job)
            manifest.write_text(json.dumps(jobs,indent=2)+'\n');print('START',name,seed,flush=True)
            tick=time.perf_counter()
            with (root/f'{name}_{seed}.log').open('w') as log:
                child=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT)
            job.update(status='finished',returncode=child.returncode,seconds=time.perf_counter()-tick)
            source=output/'imdb_full/ours/source.bin'
            if child.returncode==0 and source.exists():source.unlink()
            manifest.write_text(json.dumps(jobs,indent=2)+'\n');print('END',name,seed,child.returncode,flush=True)
    return int(any(j['returncode'] for j in jobs))


if __name__=='__main__':sys.exit(main())
