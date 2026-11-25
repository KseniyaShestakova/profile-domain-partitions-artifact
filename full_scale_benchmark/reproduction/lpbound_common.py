"""Original LpBound STATS-CEB pipeline in the shared optimizer experiment.

Online time includes the original Python frontend and solver; native LP-only
timing is reported separately. This does not mislabel precompiled LP timings as
full online estimation latency.
"""
import argparse
import json
import re
from pathlib import Path
import subprocess
import sys

from repro_paths import executable, configure
configure()
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import run_one
from factorjoin_stats import original_sql


def subplan_sql(query):
    # Upstream mistakes negative decimal literals such as -2.0 for a qualified
    # column reference. STATS thresholds are integers: serialize those exactly
    # as integers, preserving SQL meaning and leaving the upstream parser intact.
    return re.sub(r'(?<=[<>=])(-?\d+)\.0(?=\s|$)', r'\1', original_sql(query))


class OriginalLpBound:
    def __init__(self, tables, domains, training, directory, config, artifact):
        here = Path(__file__).parent
        self.log = (directory / 'lp_server.log').open('w')
        self.child = subprocess.Popen([executable('statistics_python'), str(here / 'lpbound_server.py'), str(artifact)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True, bufsize=1)
        ready = json.loads(self.child.stdout.readline())
        if not ready.get('ready'):
            raise RuntimeError(ready)
        state = json.dumps(ready['base_counts'])
        (directory / 'base_counts.json').write_text(state)
        original = json.loads((artifact / 'result.json').read_text())
        self.metrics = dict(preprocessing_seconds=original['preprocessing_seconds'],
            source_training_result=str(artifact / 'result.json'),
            serialized_state_bytes=original.get('serialized_state_bytes'),
            retained_database_bytes_upper_bound=original.get('retained_database_bytes_upper_bound', original.get('build_database_bytes',0)) + len(state.encode()),
            state_size_kind=('Statistics-only DuckDB deployment, base counts and schema; full-query parity validated' if original.get('deployment_parity') else 'Whole original database retained, including source/build tables; isolated synopsis bytes not yet measured'),
            implementation='Original Python frontend and OR-Tools solver, 5000 MCVs, 128 buckets, p_max10; native LP-only timings separate',
            singleton_extension='Stored exact base-table counts are conservative singleton bounds; filters are not estimated for singleton optimizer subplans.',
            timing_scope='SQL serialization, IPC, original parsing/statistics lookup, LP construction and solution')

    def set_query_sql(self, text, size):
        self.query_sql, self.query_size = text, size

    def estimate(self, query):
        statement = self.query_sql if getattr(self, 'query_size', None) == len(query[0]) else subplan_sql(query)
        request = {'sql': statement, 'singleton': query[0][0][0] if len(query[0]) == 1 else None}
        self.child.stdin.write(json.dumps(request) + '\n')
        self.child.stdin.flush()
        line = self.child.stdout.readline()
        if not line:
            raise RuntimeError('LpBound process terminated; inspect lp_server.log')
        result = json.loads(line)
        if 'error' in result:
            raise RuntimeError(result['error'])
        return result['estimate']

    def close(self):
        self.child.stdin.close()
        self.child.wait(timeout=30)
        self.log.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact', type=Path, required=True)
    p.add_argument('--dataset', choices=['stats','imdb_full'], default='stats')
    p.add_argument('--output', required=True)
    p.add_argument('--execution-repeats', type=int, default=3)
    p.add_argument('--skip-execution', action='store_true')
    args = p.parse_args()
    run_one.adapter = lambda method: lambda *a: OriginalLpBound(*a, artifact=args.artifact.resolve())
    settings = argparse.Namespace(dataset=args.dataset, method='lpbound', output=args.output,
        repeats=3, execution_repeats=args.execution_repeats, query_timeout=60.,
        limit=0, skip_execution=args.skip_execution, allow_inference_policy_change=False,
        reuse_result=None, walks=1000, seed=17, training_rows=100000)
    raise SystemExit(run_one.run(settings))


if __name__ == '__main__':
    main()
