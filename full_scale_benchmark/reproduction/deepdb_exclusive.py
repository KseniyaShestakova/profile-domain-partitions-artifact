"""Serialize DeepDB work with PRICE using their shared machine flock."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

from repro_paths import ROOT as root, settings, resolve, configure
configure()
results = root / 'full_scale_benchmark/results'
with (results / 'benchmark_machine.lock').open('a') as lock:
    print('Waiting for exclusive benchmark machine window', flush=True)
    fcntl.flock(lock, fcntl.LOCK_EX)
    label = Path(sys.argv[2]).stem if len(sys.argv)>2 and sys.argv[2].endswith('.py') else Path(sys.argv[1]).name
    state = dict(owner=label, pid=os.getpid(), command=sys.argv[1:],
        acquired_utc=datetime.now(timezone.utc).isoformat(), status='running')
    owner = results / 'benchmark_machine_owner.json'
    owner.write_text(json.dumps(state, indent=2)+'\n')
    print('Acquired exclusive benchmark machine window', flush=True)
    env = dict(os.environ, PYTHONHASHSEED='0', OMP_NUM_THREADS='1',
        OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', NUMBA_NUM_THREADS='1',
        VECLIB_MAXIMUM_THREADS='1', NUMEXPR_NUM_THREADS='1', LOKY_MAX_CPU_COUNT='1')
    try:
        code = subprocess.call(sys.argv[1:], cwd=root, env=env)
        state.update(status='complete' if code == 0 else 'failed', exit_code=code)
    finally:
        state['released_utc'] = datetime.now(timezone.utc).isoformat()
        owner.write_text(json.dumps(state, indent=2)+'\n')
        artifact = Path(sys.argv[sys.argv.index('--artifact')+1]).resolve() if '--artifact' in sys.argv else resolve(settings()['artifacts']['deepdb_stats'])
        artifact.mkdir(parents=True, exist_ok=True)
        with (artifact / 'windows.jsonl').open('a') as f:
            f.write(json.dumps(state)+'\n')
    sys.exit(code)
