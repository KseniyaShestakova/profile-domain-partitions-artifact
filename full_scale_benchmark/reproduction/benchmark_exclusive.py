"""Hold the shared benchmark machine lock for one complete command."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

root = Path(__file__).resolve().parents[2]
results = root / 'full_scale_benchmark/results'
with (results / 'benchmark_machine.lock').open('a') as lock:
    print('Waiting for exclusive benchmark machine window', flush=True)
    fcntl.flock(lock, fcntl.LOCK_EX)
    owner = results / 'benchmark_machine_owner.json'
    state = dict(owner='PRICE original E2E', pid=os.getpid(), command=sys.argv[1:],
                 acquired_utc=datetime.now(timezone.utc).isoformat(), status='running')
    owner.write_text(json.dumps(state, indent=2) + '\n')
    print('Acquired exclusive benchmark machine window', flush=True)
    try:
        code = subprocess.call(sys.argv[1:], cwd=root)
        state.update(status='complete' if code == 0 else 'failed', exit_code=code)
    finally:
        state['released_utc'] = datetime.now(timezone.utc).isoformat()
        owner.write_text(json.dumps(state, indent=2) + '\n')
    sys.exit(code)
