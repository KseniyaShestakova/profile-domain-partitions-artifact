"""Apply the new online protocol to an existing fresh-build recipe."""
import argparse
import json
import os
from pathlib import Path
import runpy
import sys

from protocol import ROOT, PREPARATION_SCRIPTS, sha


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--job', type=Path, required=True)
    parser.add_argument('--attempt', type=Path, required=True)
    parser.add_argument('script')
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    a = parser.parse_args()
    job = json.loads(a.job.read_text())
    manifest = json.loads(Path(os.environ['CARDEST_NATIVE_MANIFEST']).read_text())
    from dataset_end_cc import worker_boundary
    worker_boundary(job,manifest,a.attempt)
    sys.path[:0] = [str(ROOT / 'full_scale_benchmark'), str(ROOT / 'full_scale_benchmark/reproduction')]
    if Path(a.script).name not in PREPARATION_SCRIPTS:
        import run_one
        from harness import run
        def measurement(args):
            code = run(args, job, manifest, a.attempt.resolve())
            # Upstream extension pools can hang during interpreter teardown.
            # Persistence and cleanup finish before this dedicated-worker exit.
            from reproduction.upstream_cleanup import close_training_pools
            close_training_pools()
            worker_boundary(job,manifest,a.attempt,finished=True)
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(code)
        run_one.run = measurement
        if Path(a.script).resolve() == ROOT / 'full_scale_benchmark/run_one.py':
            # runpy would redefine run() in __main__, bypassing the patched
            # imported module and silently re-entering the legacy protocol.
            measurement(argparse.Namespace(method=job['method']))
    sys.argv = [a.script, *a.arguments]
    runpy.run_path(a.script, run_name='__main__')


if __name__ == '__main__':
    main()
