"""IPC reload of Financial's retained original LpBound statistics."""
import base64
import contextlib
import json
from pathlib import Path
import pickle
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'full_scale_benchmark/reproduction'), str(ROOT / 'full_scale_benchmark')]


class ReloadedLpBound:
    def __init__(self, source, directory):
        from repro_paths import executable
        self.log = (directory / 'lp_reload.log').open('w')
        self.process = subprocess.Popen([executable('statistics_python'), str(Path(__file__).resolve()),
            '--worker', str(source)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self.log, text=True, bufsize=1)
        self.metrics = self.receive()['metrics']

    def receive(self):
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError('LpBound reload worker exited; see lp_reload.log')
        response = json.loads(line)
        if 'error' in response:
            raise RuntimeError(response['error'])
        return response

    def estimate(self, query):
        self.process.stdin.write(base64.b64encode(pickle.dumps(query)).decode() + '\n')
        self.process.stdin.flush()
        return self.receive()['estimate']

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait()
        self.log.close()


def worker(source):
    out = sys.stdout
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from adapters.learned import Names
            from lpbound_transfer import Estimator
            sys.path.insert(0, str(ROOT / 'full_scale_benchmark/vendor/LpBound/src'))
            from lpbound.config.paths import LpBoundPaths as paths
            from lpbound.config.lpbound_config import LpBoundConfig
            from lpbound.acyclic.lpbound import estimate
            paths.DATA_DIR, paths.SCHEMAS_DIR = source / 'lpdata', source / 'schemas'
            paths.GENERATED_SQL_DIR = source / 'sql'
            paths.WORKLOAD_TO_DB_MAP['supplied'] = 'supplied'
            paths.CSV_DATA_DIR_MAP['supplied'] = 'supplied'
            model = Estimator.__new__(Estimator)
            model.names = Names({})
            transport = json.loads((source / 'transport.json').read_text())
            model.names.tables, model.names.columns = transport['tables'], transport['columns']
            model.counts = json.loads((source / 'base_counts.json').read_text())
            model.numeric_encoding = pickle.loads((source / 'numeric_encoding.pkl').read_bytes()) if (source / 'numeric_encoding.pkl').exists() else None
            model.config = LpBoundConfig(benchmark_name='supplied', num_mcvs=5000, num_buckets=128, p_max=10)
            model.estimate_original = estimate
            metrics = dict(json.loads((source / 'result.json').read_text())['metrics'],
                           source_result=str(source / 'result.json'),
                           preprocessing_attribution='Reloaded saved statistics; fresh original inference')
        print(json.dumps(dict(metrics=metrics)), flush=True)
    except Exception:
        print(json.dumps(dict(error=traceback.format_exc())), flush=True)
        return
    for line in sys.stdin:
        try:
            with contextlib.redirect_stdout(sys.stderr):
                value = model.estimate(pickle.loads(base64.b64decode(line)))
            result = dict(estimate=value)
        except Exception:
            result = dict(error=traceback.format_exc())
        print(json.dumps(result), file=out, flush=True)


if __name__ == '__main__':
    worker(Path(sys.argv[2]).resolve())
