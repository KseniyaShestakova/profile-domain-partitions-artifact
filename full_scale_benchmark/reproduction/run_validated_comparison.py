"""Serial comparison of currently validated original-artifact integrations.

This is deliberately not an all-method/all-dataset completeness claim. Training
costs of reloaded original models are attributed to their source runs. All online
measurement jobs here run sequentially; no archived predictions are substituted.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from repro_paths import ROOT, settings, resolve, configure
configure()
HERE = Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--output', type=Path, required=True)
p.add_argument('--wait-for', type=Path, help='Wait until this existing worker result reaches a terminal state')
p.add_argument('--execution-repeats', type=int, default=3)
p.add_argument('--only', nargs='+', help='Run only these job names, e.g. lpbound_common')
args = p.parse_args()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
manifest = {'scope': __doc__, 'status': 'waiting' if args.wait_for else 'running', 'jobs': []}
path = out / 'jobs.json'
path.write_text(json.dumps(manifest, indent=2))
if args.wait_for:
    deadline = time.monotonic() + 7200
    while True:
        try:
            record = json.loads(args.wait_for.read_text())
        except json.JSONDecodeError:
            time.sleep(1)
            continue
        if record['status'] in ('complete', 'failed', 'setup_failed', 'partial_query_failures', 'partial_execution_failures'):
            break
        if time.monotonic() > deadline:
            raise TimeoutError('Previous worker has not finished; no overlapping jobs launched')
        time.sleep(1)
manifest['status'] = 'running'
jobs = []
datasets = ['stats', 'imdb_full', 'imdb_1pct', 'financial', 'tpch_0.01', 'tpch_0.1', 'tpcds']
for dataset in datasets:
    for method in ('ours', 'duckdb'):
        jobs.append((dataset+'_'+method, [sys.executable, str(HERE.parent / 'run_one.py'), dataset, method,
            '--output', str(out), '--execution-repeats', str(args.execution_repeats), '--query-timeout', '60']))
for script, artifact in [
    ('factorjoin_stats.py', 'factorjoin_stats'),
    ('bayescard_imdb.py', 'bayescard_imdb'),
    ('deepdb_imdb.py', 'deepdb_imdb'),
    ('lpbound_common.py', 'lpbound_stats')]:
    jobs.append((script[:-3], [sys.executable, str(HERE / script), '--artifact', str(resolve(settings()['artifacts'][artifact])),
        '--output', str(out), '--execution-repeats', str(args.execution_repeats)]))
if args.only:
    unknown = set(args.only) - {name for name, _ in jobs}
    if unknown:
        raise ValueError('Unknown jobs: ' + str(sorted(unknown)))
    jobs = [(name, command) for name, command in jobs if name in args.only]
for name, command in jobs:
    record = {'name': name, 'command': command, 'status': 'running', 'started_unix': time.time()}
    manifest['jobs'].append(record)
    path.write_text(json.dumps(manifest, indent=2))
    start = time.perf_counter()
    with (out / (name + '.log')).open('w') as log:
        child = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
            env=dict(os.environ, PYTHONHASHSEED='0'))
    record.update(status='completed' if child.returncode == 0 else 'failed_or_partial',
                  exit_code=child.returncode, wall_seconds=time.perf_counter()-start)
    path.write_text(json.dumps(manifest, indent=2))
    print(name, record['status'], flush=True)
manifest['status'] = 'complete'
path.write_text(json.dumps(manifest, indent=2))
