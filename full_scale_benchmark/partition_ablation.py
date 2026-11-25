"""Run native partition variants serially, preserving every worker's evidence."""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STRATEGIES = ['frequency', 'spectral', 'degree_preserved', 'heavy', 'rank32']
DATASETS = ['financial', 'tpch_0.01', 'tpch_0.1', 'imdb_1pct', 'tpcds', 'stats', 'imdb_full']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--datasets', nargs='+', choices=DATASETS, default=DATASETS)
    parser.add_argument('--execution-repeats', type=int, default=1)
    args = parser.parse_args()
    root = Path(args.output).resolve()
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / 'manifest.json'
    if manifest.exists():
        raise FileExistsError(manifest)
    jobs = []
    for i, dataset in enumerate(args.datasets):
        order = STRATEGIES[i % 5:] + STRATEGIES[:i % 5]
        for strategy in order:
            command = [sys.executable, str(HERE / 'run_one.py'), dataset, 'ours',
                       '--output', str(root / strategy), '--partition-strategy', strategy,
                       '--preprocess-repeats', '0', '--repeats', '3',
                       '--execution-repeats', str(args.execution_repeats),
                       '--query-timeout', '60', '--seed', '17']
            job = dict(dataset=dataset, strategy=strategy, command=command, status='running')
            jobs.append(job)
            manifest.write_text(json.dumps(jobs, indent=2) + '\n')
            print('START', dataset, strategy, flush=True)
            tick = time.perf_counter()
            with (root / (dataset + '_' + strategy + '.log')).open('w') as log:
                child = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
            job.update(status='finished', returncode=child.returncode,
                       wall_seconds=time.perf_counter() - tick)
            manifest.write_text(json.dumps(jobs, indent=2) + '\n')
            print('END', dataset, strategy, child.returncode, job['wall_seconds'], flush=True)
    return int(any(job['returncode'] for job in jobs))


if __name__ == '__main__':
    raise SystemExit(main())
