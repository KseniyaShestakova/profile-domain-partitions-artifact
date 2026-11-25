"""Serial CE-only sampling ablation; no workload predicates enter blind samplers."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from partition_ablation import DATASETS

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = root/'manifest.json'
    if manifest.exists():
        raise FileExistsError(manifest)
    jobs = []
    configurations = [('degree_preserved', seed, sampling)
                      for seed in (17, 23, 41)
                      for sampling in ('workload_block', 'block', 'uniform')]
    configurations += [(strategy, 17, sampling)
                       for strategy in ('frequency', 'spectral', 'heavy', 'rank32')
                       for sampling in ('block', 'uniform')]
    for strategy, seed, sampling in configurations:
        for dataset in DATASETS:
            output = root/strategy/str(seed)/sampling
            command = [sys.executable,str(HERE/'run_one.py'),dataset,'ours',
                       '--output',str(output),'--partition-strategy',strategy,
                       '--sampling-strategy',sampling,'--seed',str(seed),
                       '--preprocess-repeats','0','--repeats','3','--skip-execution']
            job = dict(dataset=dataset,partition=strategy,seed=seed,sampling=sampling,
                       command=command,status='running')
            jobs.append(job)
            manifest.write_text(json.dumps(jobs,indent=2)+'\n')
            print('START',dataset,strategy,seed,sampling,flush=True)
            tick = time.perf_counter()
            log = root/(dataset+'_'+strategy+'_'+str(seed)+'_'+sampling+'.log')
            with log.open('w') as stream:
                child = subprocess.run(command,stdout=stream,stderr=subprocess.STDOUT)
            job.update(status='finished',returncode=child.returncode,wall_seconds=time.perf_counter()-tick)
            # This run's encoded input is transient; the synopsis and all results remain.
            source = output/dataset/'ours/source.bin'
            if child.returncode == 0 and source.exists():
                source.unlink()
            manifest.write_text(json.dumps(jobs,indent=2)+'\n')
            print('END',dataset,strategy,seed,sampling,child.returncode,flush=True)
    return int(any(j['returncode'] for j in jobs))


if __name__=='__main__':
    raise SystemExit(main())
