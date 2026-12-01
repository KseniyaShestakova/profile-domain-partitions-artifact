"""Portable entry points for sequential fresh measurements and paper figures."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
THREADS = ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
           'NUMBA_NUM_THREADS', 'NUMEXPR_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS')

def run(argv):
    print('+', ' '.join(map(str, argv)), flush=True)
    subprocess.run(list(map(str, argv)), cwd=ROOT, check=True)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stage', choices=['restore', 'verify', 'setup', 'smoke', 'baselines',
                                    'ablations', 'truecard', 'wanderjoin', 'figures', 'tables', 'all'])
    p.add_argument('--font-dir', type=Path)
    a = p.parse_args()
    for key in THREADS: os.environ[key] = '1'
    os.environ['PYTHONHASHSEED'] = '0'
    legacy = ROOT / '.server/legacy/bin/python'
    native = ROOT / 'full_scale_benchmark/server_native_duckdb/runner.py'
    def stage(name):
        if name == 'restore': run([sys.executable, 'review/unpack_data.py'])
        elif name == 'verify':
            run([sys.executable, 'review/verify_release.py'])
            run([sys.executable, 'review/verify_server.py'])
        elif name == 'setup':
            run(['bash', 'full_scale_benchmark/server_native_duckdb/setup_linux.sh'])
        elif name == 'smoke':
            run([legacy, native, 'run', '--output', 'server_runs/native_smoke', '--limit', '2'])
            run(['bash', 'full_scale_benchmark/server_wanderjoin/run.sh', 'smoke'])
            run([legacy, 'full_scale_benchmark/server_oracle/campaign.py', '--limit', '2',
                 '--output', 'server_runs/oracle_smoke'])
        elif name == 'baselines':
            run([legacy, native, 'run', '--output', 'server_runs/full'])
            # The original runner creates separate end-of-dataset PP controls.
            path = ROOT / 'server_runs/pipeline/baselines.json'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'status': 'complete', 'exit_code': 0}) + '\n')
        elif name == 'ablations':
            run([legacy, 'full_scale_benchmark/server_followup/campaign.py',
                 '--predecessor-status', 'server_runs/pipeline/baselines.json',
                 '--status', 'server_runs/pipeline/ablations.json',
                 '--output', 'server_runs/paper_tables'])
        elif name == 'truecard':
            run([legacy, 'full_scale_benchmark/server_oracle/campaign.py',
                 '--output', 'server_runs/oracle_cardinalities'])
        elif name == 'wanderjoin':
            run(['bash', 'full_scale_benchmark/server_wanderjoin/run.sh', 'run', '--archive'])
        elif name == 'tables':
            run([sys.executable, 'scripts/tables.py'])
        elif name == 'figures':
            font = ['--font-dir', a.font_dir.resolve()] if a.font_dir else []
            folder = 'full_scale_benchmark/figures/'
            for script in ['ce_tradeoff/plot.py', 'e2e_heatmaps/plot.py',
                           'e2e_heatmaps/plot_merged_e2e.py', 'e2e_heatmaps/plot_merged_execution.py',
                           'e2e_heatmaps/plot_plan_agreement.py', 'e2e_heatmaps/plot_partition_qerrors.py']:
                run([sys.executable, folder + script, *font])
        else:
            for name in ['smoke', 'baselines', 'ablations', 'truecard', 'wanderjoin']:
                stage(name)
    stage(a.stage)

if __name__ == '__main__': main()
