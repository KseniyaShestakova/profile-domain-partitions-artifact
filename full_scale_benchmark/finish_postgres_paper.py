"""Serialize PostgreSQL paper validation/build with other machine-lock users."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', required=True)
    parser.add_argument('--tectonic', required=True)
    parser.add_argument('--pdftoppm', required=True)
    args = parser.parse_args()
    out = ROOT / 'output/pdf/profile_partitions_clean_source'
    results = ROOT / 'full_scale_benchmark/results'
    env = dict(os.environ, PYTHONPYCACHEPREFIX='/tmp/cardest_postgres_paper_pycache')
    with (results / 'benchmark_machine.lock').open('a') as lock:
        print('Waiting for safe paper build window; timed campaigns retain priority', flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
        owner = dict(owner='PostgreSQL paper validation and rendering', pid=os.getpid(),
            acquired_utc=datetime.now(timezone.utc).isoformat(), command=sys.argv, status='running')
        owner_path = results / 'benchmark_machine_owner.json'
        owner_path.write_text(json.dumps(owner, indent=2) + '\n')
        print('Acquired build window after timed worker campaign', flush=True)
        def run(script, *arguments):
            subprocess.run([sys.executable, str(ROOT / 'full_scale_benchmark' / script), *arguments], cwd=ROOT, env=env, check=True)
        try:
            run('validate_postgres_baseline.py', '--output', args.results)
            run('integrate_postgres_clean_paper.py', '--results', args.results)
            verifier = 'verify_tpc_appendix.py' if (out / 'tpc_appendix_policy.json').exists() else 'verify_postgres_clean_paper.py'
            run(verifier, '--values-only')
            subprocess.run([args.tectonic, '--keep-logs', 'main.tex'], cwd=out, env=env, check=True)
            run(verifier)
            renders = ROOT / 'tmp/pdfs/postgres_clean_20261125'
            renders.mkdir(parents=True, exist_ok=True)
            subprocess.run([args.pdftoppm, '-r', '95', '-png', str(out / 'main.pdf'), str(renders / 'page')], env=env, check=True)
            owner['status'] = 'complete'
            print('Built and rendered paper; visual review remains before delivery', flush=True)
        except BaseException:
            owner['status'] = 'failed'
            raise
        finally:
            owner['released_utc'] = datetime.now(timezone.utc).isoformat()
            owner_path.write_text(json.dumps(owner, indent=2) + '\n')


if __name__ == '__main__':
    main()
