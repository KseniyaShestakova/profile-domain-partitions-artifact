"""Fresh seven-dataset Serial V-optimal + conditional counts CE/E2E campaign.

Uses the same machine lock as the neighbouring partition campaign. Never builds
or edits shared native artifacts, and never writes another campaign's evidence.
"""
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
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    results = ROOT / 'full_scale_benchmark/results'
    print('Waiting for shared benchmark machine lock; no measurements yet', flush=True)
    with (results / 'benchmark_machine.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        owner = dict(owner='Serial V-optimal conditional-count baseline', pid=os.getpid(),
                     command=sys.argv, acquired_utc=datetime.now(timezone.utc).isoformat(), status='running')
        owner_path = results / 'benchmark_machine_owner.json'
        owner_path.write_text(json.dumps(owner, indent=2) + '\n')
        print('Acquired exclusive benchmark machine window', flush=True)
        env = dict(os.environ, CARDEST_BUILD_DIR=str(ROOT / 'cpp/build-historical'),
                   PYTHONHASHSEED='0', PYTHONPYCACHEPREFIX='/tmp/cardest_serial_voptimal_pycache')
        for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'MKL_NUM_THREADS', 'NUMBA_NUM_THREADS'):
            env[name] = '1'
        failed = []
        try:
            for dataset in DATASETS:
                destination = output / dataset / 'ours/result.json'
                if destination.exists():
                    raise FileExistsError('Refusing to overwrite evidence: ' + str(destination))
                budget_path = results / 'block_only_comparison_20261106' / dataset / 'ours/result.json'
                budget = json.loads(budget_path.read_text())['metrics']['serialized_state_bytes']
                command = [sys.executable, str(ROOT / 'full_scale_benchmark/run_one.py'), dataset, 'ours',
                           '--output', str(output), '--partition-strategy', 'serial_voptimal',
                           '--sampling-strategy', 'conditional_budget', '--rows-per-table', '8192',
                           '--synopsis-budget-bytes', str(budget), '--preprocess-repeats', '0',
                           '--seed', '17', '--repeats', '3', '--execution-repeats', '3', '--query-timeout', '60']
                print('START', dataset, flush=True)
                with (output / (dataset + '.log')).open('x') as log:
                    child = subprocess.run(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
                print('END', dataset, child.returncode, flush=True)
                if child.returncode:
                    failed.append(dataset)
            owner.update(status='failed' if failed else 'complete', failed_datasets=failed)
            (output / 'campaign.json').write_text(json.dumps(dict(owner,
                driver_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()), indent=2) + '\n')
        finally:
            owner['released_utc'] = datetime.now(timezone.utc).isoformat()
            owner_path.write_text(json.dumps(owner, indent=2) + '\n')
        return int(bool(failed))


if __name__ == '__main__':
    raise SystemExit(main())
