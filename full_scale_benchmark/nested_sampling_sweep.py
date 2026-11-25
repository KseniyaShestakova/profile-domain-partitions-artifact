"""Paired current versus fixed-stratum nested sampling on full IMDb/JOB-light."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SEEDS = [17, 23, 41, 53, 67, 79, 97, 109, 127, 149]
BUDGETS = [8192, 10240, 12288, 16384]
SAMPLERS = ['block', 'nested_block']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / 'manifest.json'
    if manifest.exists():
        raise FileExistsError('Use a fresh output directory')
    protocol = dict(dataset='imdb_full', partition='degree_preserved', blocks=64,
                    samplers=SAMPLERS, budgets=BUDGETS, seeds=SEEDS, anchor=8192,
                    execution=False, workload_aware=False,
                    note='All configurations fixed before examining outcomes; equal caps on all six tables.')
    (root / 'protocol.json').write_text(json.dumps(protocol, indent=2) + '\n')
    jobs = []
    for seed in SEEDS:
        for budget in BUDGETS:
            for sampler in SAMPLERS:
                output = root / sampler / str(budget) / str(seed)
                command = [sys.executable, str(HERE / 'run_one.py'), 'imdb_full', 'ours',
                           '--output', str(output), '--partition-strategy', 'degree_preserved',
                           '--sampling-strategy', sampler, '--rows-per-table', str(budget),
                           '--seed', str(seed), '--preprocess-repeats', '0', '--repeats', '3',
                           '--skip-execution']
                job = dict(seed=seed, budget=budget, sampler=sampler, command=command, status='running')
                jobs.append(job)
                manifest.write_text(json.dumps(jobs, indent=2) + '\n')
                print('START', sampler, budget, seed, flush=True)
                start = time.perf_counter()
                with (root / f'{sampler}_{budget}_{seed}.log').open('w') as log:
                    child = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
                job.update(status='finished', returncode=child.returncode, seconds=time.perf_counter()-start)
                manifest.write_text(json.dumps(jobs, indent=2) + '\n')
                if child.returncode:
                    raise RuntimeError(f'Failed: {sampler}, {budget}, {seed}')
                source = output / 'imdb_full/ours/source.bin'
                if source.exists():
                    source.unlink()
                print('END', sampler, budget, seed, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
