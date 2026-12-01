"""Isolated indexed worker using the same saved estimators and native injection."""
import argparse
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE/'reproduction')]


def wait_for_supplement(args):
    """Hold remaining baselines before data/model loading for an inserted stage."""
    if args.method in {'conditional','factorjoin','factorjoin_stats100','factorjoin_job_sampling','duckdb','postgres'}:
        return
    import time
    for parent in (args.output.resolve(), *args.output.resolve().parents):
        request=parent/'factorjoin_optimized_queue.json'
        if not request.exists():continue
        while True:
            state=json.loads(request.read_text())
            if state['status'] in ('finished','failed','cancelled'):return
            marker=parent/'factorjoin_optimized_gate.json'
            temp=marker.with_suffix('.tmp')
            temp.write_text(json.dumps(dict(status='held_before_loading',pid=os.getpid(),
                                            dataset=args.dataset,method=args.method,index_mode=args.index_mode))+'\n')
            temp.replace(marker)
            time.sleep(5)
        return


def configure_diagnostics(run_one):
    import faulthandler
    import types
    # The crash coincided with a periodic dump; this is a mitigation, not proof
    # that the watchdog caused the Python allocator fault. Retain fatal traces.
    run_one.faulthandler = types.SimpleNamespace(enable=faulthandler.enable,
                                                dump_traceback_later=lambda *args, **kwargs: None,
                                                cancel_dump_traceback_later=lambda: None)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset', required=True)
    p.add_argument('--method', required=True)
    p.add_argument('--index-mode', choices=['pk', 'pk_fk'], required=True)
    p.add_argument('--library', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--execution-repeats', type=int, default=3)
    p.add_argument('--query-timeout', type=float, default=60)
    p.add_argument('--limit', type=int, default=0)
    p.add_argument('--resume-result', type=Path)
    a = p.parse_args()
    wait_for_supplement(a)
    if a.resume_result:
        prior=json.loads(a.resume_result.read_text())
        if prior['configuration'].get('index_mode') != a.index_mode:
            raise ValueError('Cannot resume with a different index treatment')
    os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'] = str(a.library.resolve())
    from native_duckdb.indexed_executor import configure
    configure(a.dataset, a.index_mode)
    import run_one
    configure_diagnostics(run_one)
    original_run = run_one.run

    def run(settings):
        settings.index_mode = a.index_mode
        return original_run(settings)

    run_one.run = run
    from native_duckdb.run_matrix import worker
    worker(a)


if __name__ == '__main__':
    main()
