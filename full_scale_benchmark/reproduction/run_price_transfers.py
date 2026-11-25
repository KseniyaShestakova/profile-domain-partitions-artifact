"""Original PRICE transfers after permitting local PostgreSQL shared memory."""
from pathlib import Path
import json
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'full_scale_benchmark/results/original_matrix_20261112'
OUT=BASE/'price_retry'
path=BASE/'price_retry_jobs.json'
manifest=json.loads(path.read_text()) if path.exists() else {'jobs':[]}
for ds in ('imdb_1pct','financial','tpch_0.01','tpch_0.1'):
    if any(r['dataset']==ds for r in manifest['jobs']):continue
    command=[sys.executable,str(Path(__file__).with_name('run_price_shared_duckdb.py')),
             '--output',str(OUT),'--datasets',ds]
    row=dict(dataset=ds,method='price',command=command,status='running')
    manifest['jobs'].append(row);path.write_text(json.dumps(manifest,indent=2))
    tick=time.perf_counter()
    with (BASE/f'{ds}_price_retry.log').open('w') as log:
        try:code=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=7200).returncode
        except subprocess.TimeoutExpired:code=124
    row.update(exit_code=code,wall_seconds=time.perf_counter()-tick,
               status='complete' if code==0 else 'failed_or_partial')
    path.write_text(json.dumps(manifest,indent=2));print(ds,row['status'],flush=True)
manifest['status']='complete';path.write_text(json.dumps(manifest,indent=2))
