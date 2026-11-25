"""Fresh seven-dataset standalone PostgreSQL CE and shared-engine E2E campaign."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ('stats', 'imdb_1pct', 'imdb_full', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--datasets', nargs='+', choices=DATASETS, default=DATASETS)
    parser.add_argument('--limit', type=int, default=0, help='Smoke checks only; full paper campaign uses zero')
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = ROOT / 'full_scale_benchmark/results'
    with (results / 'benchmark_machine.lock').open('a') as lock:
        print('Waiting for shared benchmark machine lock', flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
        owner = dict(owner='Standalone PostgreSQL CE', pid=os.getpid(), command=sys.argv,
            acquired_utc=datetime.now(timezone.utc).isoformat(), status='running')
        owner_path = results / 'benchmark_machine_owner.json'
        owner_path.write_text(json.dumps(owner, indent=2) + '\n')
        print('Acquired exclusive benchmark machine window', flush=True)
        env = dict(os.environ, PYTHONHASHSEED='0')
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'MKL_NUM_THREADS', 'NUMBA_NUM_THREADS'):
            env[name] = '1'
        failed = []
        jobs = []
        try:
            for dataset in args.datasets:
                if (output / dataset / 'postgres/result.json').exists():
                    raise FileExistsError('Refusing to overwrite dataset evidence: ' + dataset)
                command = [sys.executable, str(ROOT / 'full_scale_benchmark/run_one.py'),
                    dataset, 'postgres', '--output', str(output), '--seed', '17',
                    '--repeats', '3', '--execution-repeats', '3', '--query-timeout', '60',
                    '--limit', str(args.limit)]
                print('START', dataset, flush=True)
                with (output / (dataset + '.log')).open('x') as log:
                    child = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
                jobs.append(dict(dataset=dataset, exit_code=child.returncode))
                if child.returncode:
                    failed.append(dataset)
                print('END', dataset, child.returncode, flush=True)
                (output / 'jobs.json').write_text(json.dumps(jobs, indent=2) + '\n')
            owner.update(status='failed' if failed else 'complete', failed_datasets=failed)
        finally:
            owner['released_utc'] = datetime.now(timezone.utc).isoformat()
            owner_path.write_text(json.dumps(owner, indent=2) + '\n')
            (output / 'campaign.json').write_text(json.dumps(dict(owner,
                driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), indent=2) + '\n')
        return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
