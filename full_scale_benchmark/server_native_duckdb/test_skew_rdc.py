"""Dictionary bag semantics, empty-feature RDC handling and native isolation."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import ROOT, validate_result
from skew_rdc import empty_dictionary_rdc


class EmptyFeatureTests(unittest.TestCase):
    def test_only_dictionary_pairs_are_zero_and_callback_is_restored(self):
        calls = []
        def original(*args, **kwargs):
            calls.append((args, kwargs))
            return .72
        module = SimpleNamespace(max_rdc=original)
        model = SimpleNamespace(names=SimpleNamespace(tables={'keydict': 'dictionary'}),
            schema=SimpleNamespace(table_dictionary={'dictionary': SimpleNamespace(attributes=['k'], primary_key=['k'])}))
        audit = []
        with self.assertRaisesRegex(RuntimeError, 'training failure'):
            with empty_dictionary_rdc(model, module, audit):
                self.assertEqual(module.max_rdc(model.schema, 'r', 'dictionary', None), 0)
                self.assertEqual(module.max_rdc(model.schema, 'r', 's', 'samples', k=10), .72)
                self.assertEqual(len(calls), 1)
                raise RuntimeError('training failure')
        self.assertIs(module.max_rdc, original)
        self.assertEqual(len(audit), 1)

    def test_real_features_cannot_be_silently_discarded(self):
        module = SimpleNamespace(max_rdc=lambda *args: 1)
        model = SimpleNamespace(names=SimpleNamespace(tables={'keydict': 'dictionary'}),
            schema=SimpleNamespace(table_dictionary={'dictionary': SimpleNamespace(attributes=['k', 'feature'], primary_key=['k'])}))
        with self.assertRaisesRegex(ValueError, 'non-key features'):
            with empty_dictionary_rdc(model, module, []):
                pass


AVAILABLE = all(importlib.util.find_spec(name) for name in ('duckdb', 'pandas', 'numpy', 'sqlglot'))


@unittest.skipUnless(AVAILABLE, 'Requires benchmark Python dependencies')
class BridgeTests(unittest.TestCase):
    def setUp(self):
        sys.path[:0] = [str(ROOT / 'full_scale_benchmark'), str(ROOT / 'full_scale_benchmark/reproduction')]
        import numpy as np
        import pandas as pd
        self.tables = {name: pd.DataFrame(dict(k=[0, 0, 1, 1, 1, 2],
            cohort=[0, 0, 1, 1, 0, 2], active=[1, 1, 1, 0, 1, 1])) for name in ('r', 's', 't')}
        self.domains = {'key': [(t, 'k') for t in self.tables]}
        self.queries = []
        for arity in (2, 3):
            for low, high in [(0, 3), (1, 2), (8, 9)]:
                atoms = [(t, ['k'], [0], [('cohort', np.greater_equal, low),
                    ('cohort', np.less, high), ('active', np.equal, 1)]) for t in list(self.tables)[:arity]]
                self.queries.append((atoms, ['key'], [arity]))

    def test_all_subset_sql_preserves_duplicates_filters_and_empty_answers(self):
        from skew_rdc import validate_transport
        with tempfile.TemporaryDirectory() as folder:
            extended, _, transport, audit = validate_transport(self.tables, self.domains, self.queries, Path(folder))
        self.assertEqual(audit['connected_subplans'], 30)
        self.assertEqual(audit['dictionary_rows'], 3)
        self.assertTrue(any(row['exact_count'] == 0 for row in audit['rows']))
        self.assertIn('bridge', transport.statement(self.queries[0]))
        self.assertNotIn('keydict', self.tables)
        self.assertEqual(len(extended['r']), len(self.tables['r']))

    def test_non_null_dictionary_contract_is_enforced(self):
        from skew_rdc import bridge_tables
        self.tables['r'].loc[0, 'k'] = float('nan')
        with self.assertRaisesRegex(ValueError, 'non-NULL'):
            bridge_tables(self.tables, self.domains)

    @unittest.skipUnless(os.environ.get('CARDEST_NATIVE_DUCKDB_LIBRARY'), 'Requires native DuckDB')
    def test_rdc_transport_stays_out_of_executor_and_all_repeats_use_injection(self):
        import harness
        import deepdb_rdc_transfer
        from common import sql
        from skew_rdc import independent_count, transport_for
        queries = [self.queries[0], self.queries[3]]
        identities = [dict(index=i, sql=sql(q), truth=independent_count(self.tables, q)) for i, q in enumerate(queries)]
        specs = [dict(sql=r['sql'], truth=r['truth']) for r in identities]
        manifest = dict(protocol=dict(untimed_warmups=1, execution_repeats=3),
                        datasets={'skew': dict(queries=identities)})
        job = dict(id='skew__deepdb', dataset='skew', method='deepdb', direct=True, configuration=dict(seed=17))
        constructors = []
        class ModelStandIn:
            def __init__(self, tables, domains, training, directory, config, training_context=None):
                constructors.append(dict(tables=set(tables), context=training_context))
                self.transport, _ = transport_for(tables, domains)
                self.metrics = {'test_model': True}
            def statement(self, query):
                return self.transport.statement(query)
            def estimate(self, query):
                return 17.0
        with tempfile.TemporaryDirectory() as folder:
            attempt = Path(folder)
            mf = attempt / 'manifest.json'
            mf.write_text(json.dumps(manifest))
            with patch.dict(os.environ, dict(CARDEST_NATIVE_MANIFEST=str(mf), CARDEST_NATIVE_LIMIT='0')):
                with patch.object(deepdb_rdc_transfer, 'OriginalRDC', ModelStandIn), patch.object(harness, 'load_skew', return_value=(self.tables, self.domains, specs, queries)):
                    code = harness.run(argparse.Namespace(method='deepdb'), job, manifest, attempt)
            result = json.loads((attempt / 'measurement/result.json').read_text())
        self.assertEqual(code, 0, result.get('error'))
        self.assertEqual(validate_result(result, identities), [])
        self.assertEqual(constructors[0]['tables'], {'r', 's', 't', 'keydict'})
        self.assertIsNotNone(constructors[0]['context'])
        for row in result['rows']:
            for sample in row['warmups'] + row['end_to_end']:
                self.assertEqual(set(sample['native_engine']['table_rows']), {'r', 's', 't'})
                self.assertTrue(sample['native_trace_values_verified'])
                self.assertTrue(all(set(item['tables']) <= {'r', 's', 't'} for item in sample['injected_estimates']))


if __name__ == '__main__':
    unittest.main()
