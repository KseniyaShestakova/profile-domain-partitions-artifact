"""Protocol failures and a tiny real indexed DuckDB warmup/repetition check."""
import argparse
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import ROOT, methods, validate_result


class ProtocolTests(unittest.TestCase):
    def test_agreed_roster(self):
        self.assertEqual(sum(len(methods(d)) for d in ('stats', 'financial', 'imdb_full')), 42)
        for dataset in ('stats', 'financial', 'imdb_full', 'skew'):
            self.assertNotIn('block', methods(dataset))
            self.assertNotIn('workload_block', methods(dataset))
        self.assertEqual(len(methods('skew')), 13)
        self.assertIn('deepdb', methods('skew'))
        self.assertIn('deepdb_relationship', methods('skew'))
        for dataset in ('stats', 'financial', 'imdb_full', 'skew'):
            self.assertIn('postgres', methods(dataset))
            self.assertIn('postgres19', methods(dataset))

    def record(self):
        sample = dict(status='ok', result_count=4, truth_verified=True,
            optimizer='native_duckdb_injected', injected_estimates=[dict(tables=['a'], estimate=4)],
            native_engine=dict(threads=1, disabled_optimizers='',
                index_treatment=dict(mode='pk_fk', catalog_verified=True)))
        row = dict(index=0, sql='SQL', truth=4, warmups=[copy.deepcopy(sample)],
                   end_to_end=[copy.deepcopy(sample) for _ in range(3)])
        return dict(method='conditional', rows=[row])

    def test_missing_warmup_is_never_complete(self):
        record = self.record()
        expected = [dict(index=0, sql='SQL', truth=4)]
        self.assertEqual(validate_result(record, expected), [])
        record['rows'][0]['warmups'] = []
        self.assertTrue(validate_result(record, expected))

    def test_wrong_truth_or_optimizer_is_rejected(self):
        expected = [dict(index=0, sql='SQL', truth=4)]
        for key, value in [('result_count', 3), ('optimizer', 'external_left_deep')]:
            record = self.record()
            record['rows'][0]['end_to_end'][0][key] = value
            with self.assertRaises(ValueError):
                validate_result(record, expected)

    def test_failed_attempts_retain_coverage(self):
        record = self.record()
        record['rows'][0]['end_to_end'][1] = dict(status='failed_or_timeout', error='explicit failure')
        self.assertTrue(validate_result(record, [dict(index=0, sql='SQL', truth=4)]))


@unittest.skipUnless(os.environ.get('CARDEST_NATIVE_DUCKDB_LIBRARY'), 'Requires built native engine')
class RealHarnessTest(unittest.TestCase):
    def run_toy(self, external=False):
        sys.path[:0] = [str(ROOT / 'full_scale_benchmark'), str(ROOT / 'full_scale_benchmark/reproduction')]
        import pandas as pd
        import run_one
        from common import full, sql
        import harness
        tables = {'title': pd.DataFrame({'id': range(20)})}
        for table in ('cast_info', 'movie_companies', 'movie_info', 'movie_info_idx', 'movie_keyword'):
            tables[table] = pd.DataFrame({'movie_id': [i % 20 for i in range(40)]})
        query = ([('title', ['id'], [0], []), ('movie_info', ['movie_id'], [0], [])], ['movie'], [2])
        expected = [dict(index=0, sql=sql(query), truth=40)]
        method = 'external_test' if external else 'duckdb'
        job = dict(id='imdb_full__' + method, dataset='imdb_full', method=method,
                   configuration=dict(seed=17), direct=False)
        manifest = dict(protocol=dict(execution_repeats=3, untimed_warmups=1),
                        datasets=dict(imdb_full=dict(queries=expected)))
        with tempfile.TemporaryDirectory() as folder:
            attempt = Path(folder)
            mf = attempt / 'manifest.json'
            mf.write_text(json.dumps(manifest))
            with patch.dict(os.environ, dict(CARDEST_NATIVE_MANIFEST=str(mf), CARDEST_NATIVE_LIMIT='0')):
                with patch.object(full.bench.study, 'load', return_value=(tables, {'movie': [('title', 'id'), ('movie_info', 'movie_id')]},
                     [dict(sql=sql(query), truth=40)], [query])), patch.object(full, 'training_filters', return_value={}):
                    class ExternalEstimator:
                        metrics = {}
                        def estimate(self, query):
                            return 17.0
                    factory = (lambda _: lambda *args: ExternalEstimator()) if external else run_one.adapter
                    with patch.object(run_one, 'adapter', factory):
                        code = harness.run(argparse.Namespace(method=method), job, manifest, attempt)
            record = json.loads((attempt / 'measurement/result.json').read_text())
            self.assertEqual(code, 0, record.get('error'))
            self.assertEqual(validate_result(record, expected), [])
            row = record['rows'][0]
            self.assertEqual([s['repetition'] for s in row['warmups'] + row['end_to_end']], [-1, 0, 1, 2])
            self.assertEqual(len(row['end_to_end'][0]['native_engine']['index_treatment']['indexes']), 6)
            if external:
                self.assertTrue(all(s['native_trace_values_verified'] > 0 for s in row['warmups'] + row['end_to_end']))

    def test_one_real_warmup_and_three_fresh_native_prepares(self):
        self.run_toy()

    def test_external_estimates_are_consumed_in_all_four_attempts(self):
        self.run_toy(external=True)


if __name__ == '__main__':
    unittest.main()
