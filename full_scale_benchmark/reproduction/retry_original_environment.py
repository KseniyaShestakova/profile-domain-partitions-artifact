"""Retry pre-model environment failures, preserving their original logs."""
from pathlib import Path
import json
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / 'full_scale_benchmark/results/original_matrix_20261112'
SCRIPTS = Path(__file__).resolve().parent
OUT = BASE / 'environment_retry'
manifest_path = BASE / 'environment_retry_jobs.json'
manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {'jobs': []}
legacy = ROOT / 'multidataset_study/bc-env/bin/python'
modern = SCRIPTS / 'lp-env/bin/python'
jobs = []
for ds in ('tpch_0.01', 'imdb_1pct', 'financial', 'tpch_0.1', 'tpcds'):
    jobs.append((ds, 'lpbound', [str(legacy), str(SCRIPTS / 'lpbound_transfer.py'), ds, '--output', str(OUT)]))
for ds in ('imdb_1pct', 'financial', 'tpch_0.01', 'tpch_0.1'):
    jobs.append((ds, 'price', [str(legacy), str(SCRIPTS / 'run_price_shared_duckdb.py'), '--output', str(OUT), '--datasets', ds]))
for ds, method, command in jobs:
    if any(r['dataset'] == ds and r['method'] == method for r in manifest['jobs']):
        continue
    record = dict(dataset=ds, method=method, command=command, status='running')
    manifest['jobs'].append(record)
    manifest_path.write_text(json.dumps(manifest, indent=2))
    tick = time.perf_counter()
    with (BASE / f'{ds}_{method}_environment_retry.log').open('w') as log:
        try:
            code = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=7200).returncode
        except subprocess.TimeoutExpired:
            code = 124
    record.update(exit_code=code, wall_seconds=time.perf_counter()-tick,
                  status='complete' if code == 0 else 'failed_or_partial')
    manifest_path.write_text(json.dumps(manifest, indent=2))
    print(ds, method, record['status'], flush=True)
manifest['status'] = 'complete'
manifest_path.write_text(json.dumps(manifest, indent=2))
