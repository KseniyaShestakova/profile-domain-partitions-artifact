"""Run original Wander Join serially; optionally wait for another serial queue."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--datasets', nargs='+', default=['imdb_full', 'imdb_1pct', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds'])
parser.add_argument('--wait-for', type=Path, help='Another serial runner jobs.json; wait for complete')
parser.add_argument('--budget-ms', type=int, default=100)
parser.add_argument('--execution-repeats', type=int, default=3)
args = parser.parse_args()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
record = {'status': 'waiting' if args.wait_for else 'running', 'jobs': []}
path = out / 'jobs.json'
path.write_text(json.dumps(record, indent=2))
while args.wait_for:
    status = json.loads(args.wait_for.read_text())['status']
    if status == 'complete':
        break
    time.sleep(2)
record['status'] = 'running'
for dataset in args.datasets:
    command = [sys.executable, str(HERE / 'xdb_common.py'), dataset, '--output', str(out / dataset),
               '--budget-ms', str(args.budget_ms), '--execution-repeats', str(args.execution_repeats)]
    job = {'dataset': dataset, 'status': 'running', 'command': command}
    record['jobs'].append(job)
    path.write_text(json.dumps(record, indent=2))
    start = time.perf_counter()
    with (out / (dataset + '.log')).open('w') as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
    job.update(status='completed' if result.returncode == 0 else 'failed_or_partial',
               exit_code=result.returncode, wall_seconds=time.perf_counter()-start)
    path.write_text(json.dumps(record, indent=2))
    print(dataset, job['status'], flush=True)
record['status'] = 'complete'
path.write_text(json.dumps(record, indent=2))
