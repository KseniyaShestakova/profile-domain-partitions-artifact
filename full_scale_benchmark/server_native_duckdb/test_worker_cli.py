"""The actual worker CLI must never fall through into legacy __main__.run."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import ROOT, HERE, validate_result, sha


@unittest.skipUnless(os.environ.get('CARDEST_NATIVE_DUCKDB_LIBRARY'), 'Requires native DuckDB')
class WorkerCLITests(unittest.TestCase):
    def test_run_one_cli_uses_limit_warmup_and_three_native_repetitions(self):
        if not all(importlib.util.find_spec(name) for name in ('duckdb', 'numpy', 'pandas')):
            self.skipTest('Requires benchmark dependencies')
        package = ROOT / 'datasets/SKEW-2'
        cases = json.loads((package / 'manifest.json').read_text())['cases']
        case = next(c for c in cases if c['id'] == 'seed17_rho0.95_beta0.5')
        expected = [dict(index=i, sql=row['sql'], truth=row['truth']) for i, row in enumerate(case['rows'])]
        manifest = dict(protocol=dict(untimed_warmups=1, execution_repeats=3, query_timeout_seconds=60),
                        datasets=dict(skew=dict(case=case['id'], queries=expected)))
        job = dict(id='skew__duckdb', dataset='skew', method='duckdb', direct=False,
                   configuration=dict(seed=17))
        with tempfile.TemporaryDirectory() as folder:
            attempt = Path(folder)
            mf, jf = attempt / 'manifest.json', attempt / 'job.json'
            mf.write_text(json.dumps(manifest))
            jf.write_text(json.dumps(job))
            env = dict(os.environ, CARDEST_NATIVE_MANIFEST=str(mf), CARDEST_NATIVE_LIMIT='2')
            command = [sys.executable, str(HERE / 'worker.py'), '--job', str(jf),
                       '--attempt', str(attempt), str(ROOT / 'full_scale_benchmark/run_one.py'),
                       'skew', 'duckdb']
            completed = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            data = json.loads((attempt / 'measurement/result.json').read_text())
            self.assertEqual(len(data['rows']), 2)
            self.assertEqual(validate_result(data, expected, 2), [])
            self.assertFalse((attempt / 'evaluation').exists())
            # Simulate a saved 60-second timeout, then exercise the actual CLI
            # retry/merge path with native prepares at the new 120-second budget.
            data['rows'][0]['end_to_end'][0] = dict(status='failed_or_timeout',
                error='RuntimeError: INTERRUPT Error: Interrupted!')
            source = attempt / 'old_timeout_result.json'
            source.write_text(json.dumps(data))
            old_hash = sha(source)
            retry_spec = attempt / 'retry_spec.json'
            retry_spec.write_text(json.dumps(dict(source=str(source), source_sha256=old_hash,
                indices=[0], source_timeout_seconds=60, timeout_seconds=120)))
            manifest['protocol']['query_timeout_seconds'] = 120
            mf.write_text(json.dumps(manifest))
            retried = attempt / 'retry'
            retried.mkdir()
            command[command.index('--attempt') + 1] = str(retried)
            env['CARDEST_NATIVE_RETRY_SPEC'] = str(retry_spec)
            completed = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            merged = json.loads((retried / 'measurement/result.json').read_text())
            self.assertEqual(validate_result(merged, expected, 2), [])
            self.assertEqual(merged['rows'][1], data['rows'][1])
            self.assertEqual(sha(source), old_hash)
            replacement = merged['rows'][0]
            self.assertEqual(replacement['supersedes']['source_sha256'], old_hash)
            self.assertTrue(all(s['query_timeout_seconds']==120 for s in replacement['warmups']+replacement['end_to_end']))
            partial=attempt/'partial.json'
            merged['rows'][1]['end_to_end']=merged['rows'][1]['end_to_end'][:1]
            merged.pop('timeout_retry',None)
            partial.write_text(json.dumps(merged))
            completion=attempt/'completion.json'
            completion.write_text(json.dumps(dict(source=str(partial),source_sha256=sha(partial))))
            resumed=attempt/'completion';resumed.mkdir()
            command[command.index('--attempt')+1]=str(resumed)
            env.pop('CARDEST_NATIVE_RETRY_SPEC')
            env['CARDEST_NATIVE_COMPLETION_SPEC']=str(completion)
            completed=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
            self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)
            final=json.loads((resumed/'measurement/result.json').read_text())
            self.assertEqual(validate_result(final,expected,2),[])
            self.assertEqual(final['rows'][0],merged['rows'][0])
            self.assertEqual(final['rows'][1]['end_to_end'][0],merged['rows'][1]['end_to_end'][0])
            self.assertNotIn('skew__duckdb 0 ',completed.stdout)
            self.assertIn('skew__duckdb 1 ',completed.stdout)


if __name__ == '__main__':
    unittest.main()
