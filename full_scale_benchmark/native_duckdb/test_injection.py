"""Integration checks against the actual patched engine, including negative controls."""
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_duckdb.connection import Connection
from native_optimizer import verify_plan, verify_injection_trace


class InjectionTests(unittest.TestCase):
    def setUp(self):
        self.db = Connection(os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'])
        self.db.query('SET threads=1')
        for name, n in [('a', 100), ('b', 200), ('c', 300)]:
            self.db.query(f'CREATE TABLE {name} AS SELECT i % 10 AS k FROM range({n}) t(i)')
        self.statement = 'SELECT count(*) FROM a, b, c WHERE a.k=b.k AND a.k=c.k'

    def tearDown(self):
        self.db.close()

    def estimates(self, ab=777):
        return {('a',): 100, ('b',): 200, ('c',): 300, ('a', 'b'): ab,
                ('a', 'c'): 900000, ('b', 'c'): 800000, ('a', 'b', 'c'): 12345}

    def plan(self):
        return json.loads(self.db.query('EXPLAIN (FORMAT JSON) ' + self.statement)[0][1])

    def test_estimates_reach_search_and_physical_plan_and_keep_results(self):
        estimates = self.estimates()
        self.db.install(estimates)
        checked = verify_plan(self.plan(), estimates)
        self.assertTrue(any(x['tables'] == ['a', 'b'] for x in checked))
        self.assertTrue(any(x['estimate'] == 12345 for x in checked))
        consumed = {tuple(x['tables']) for x in self.db.trace()}
        self.assertIn(('a', 'b'), consumed)
        self.assertIn(('a', 'c'), consumed)
        self.assertIn(('b', 'c'), consumed)
        self.assertEqual(int(self.db.query(self.statement)[0][0]), 60000)

    def test_changing_estimates_changes_native_join_tree(self):
        first = self.estimates()
        self.db.install(first)
        a = verify_plan(self.plan(), first)
        second = self.estimates(ab=999999)
        second[('a', 'c')] = 7
        self.db.install(second)
        b = verify_plan(self.plan(), second)
        pairs = lambda checks: {tuple(x['tables']) for x in checks if len(x['tables']) == 2}
        self.assertNotEqual(pairs(a), pairs(b))
        self.assertEqual(pairs(b), {('a', 'c')})

    def test_clear_restores_native_estimates(self):
        self.db.install({})
        before = self.plan()
        self.db.install(self.estimates())
        self.assertNotEqual(before, self.plan())
        self.db.install({})
        self.assertEqual(before, self.plan())
        self.assertEqual(self.db.trace(), [])

    def test_missing_subset_is_an_error(self):
        self.db.install({('a',): 100})
        with self.assertRaisesRegex(RuntimeError, 'Missing injected cardinality'):
            self.plan()

    def test_consumption_audit_rejects_stale_and_unexpected_values(self):
        supplied = {('a',): 100., ('a', 'b'): 777.25}
        self.assertEqual(verify_injection_trace([
            dict(tables=['b','a'], estimate=777.25),
            dict(tables=['a'], estimate=100.)], supplied), 2)
        with self.assertRaisesRegex(AssertionError, 'differs from supplied map'):
            verify_injection_trace([dict(tables=['a'], estimate=99.)], supplied)
        with self.assertRaisesRegex(AssertionError, 'differs from supplied map'):
            verify_injection_trace([dict(tables=['c'], estimate=100.)], supplied)
        with self.assertRaisesRegex(AssertionError, 'no supplied estimates'):
            verify_injection_trace([], supplied)
        self.assertEqual(verify_injection_trace([], supplied, allow_empty=True), 0)
        with self.assertRaisesRegex(AssertionError, 'differs from supplied map'):
            verify_injection_trace([dict(tables=['a'], estimate=100.)], {})

    def test_zero_estimates_do_not_prove_an_empty_result(self):
        estimates = {key: 0 for key in self.estimates()}
        self.db.install(estimates)
        verify_plan(self.plan(), estimates)
        self.assertEqual(int(self.db.query(self.statement)[0][0]), 60000)

    def test_multidomain_chain_consumes_connected_subsets(self):
        self.db.query('ALTER TABLE b ADD COLUMN j BIGINT DEFAULT 1')
        self.db.query('ALTER TABLE c ADD COLUMN j BIGINT DEFAULT 1')
        self.statement = 'SELECT count(*) FROM a,b,c WHERE a.k=b.k AND b.j=c.j'
        estimates = self.estimates()
        del estimates[('a', 'c')]
        self.db.install(estimates)
        checked = verify_plan(self.plan(), estimates)
        self.assertTrue(checked)
        self.assertEqual(int(self.db.query(self.statement)[0][0]), 600000)

    def test_snapshot_preserves_sql_types_nulls_and_large_integers(self):
        import duckdb
        from native_optimizer import connection, _connections
        original = duckdb.connect()
        try:
            original.execute('CREATE TABLE numeric_source(k BIGINT, v DOUBLE)')
            original.execute('INSERT INTO numeric_source VALUES (9007199254740993, 1.25), (NULL, NULL)')
            copied = connection(original)
            self.assertEqual(copied.query('SELECT k::VARCHAR,v::VARCHAR FROM numeric_source ORDER BY k NULLS LAST'),
                             [('9007199254740993', '1.25'), (None, None)])
            self.assertEqual(copied.metadata['table_rows'], {'numeric_source': 2})
        finally:
            copied = _connections.pop(id(original), None)
            if copied:
                copied.close()
            original.close()

    def test_proven_empty_native_plan_needs_no_estimator_hook(self):
        import duckdb
        import numpy as np
        from native_optimizer import execute, _connections
        original = duckdb.connect()
        class ExternalEstimator:
            def estimate(self, query):
                return 100.0
        try:
            for table in ('x', 'y'):
                original.execute(f'CREATE TABLE {table} AS SELECT i AS k FROM range(1,3) t(i)')
            query = ([('x', ['k'], [0], [('k', np.less, 0)]),
                      ('y', ['k'], [0], [])], ['key'], [2])
            result = execute(original, query, ExternalEstimator(), 0, 2)
            self.assertEqual(result['status'], 'ok')
            self.assertTrue(result['native_simplified_empty_result'])
        finally:
            copied = _connections.pop(id(original), None)
            if copied:
                copied.close()
            original.close()

    def test_pk_bridge_preserves_fact_join_and_ignores_full_query_sql(self):
        import duckdb
        import pandas as pd
        from common import sql
        from native_duckdb.pk_bridge import ImdbPKBridge
        tables = dict(title=pd.DataFrame({'id': [1., 2.]}),
                      movie_info=pd.DataFrame({'movie_id': [1., 1., 2., None]}),
                      movie_companies=pd.DataFrame({'movie_id': [1., 1., 2., None]}))
        original = duckdb.connect()
        class Base:
            metrics = {}
            query_size = 3
            def estimate(self, query):
                if self.query_size == len(query[0]):
                    return 999  # Detect accidental reuse of full-query context.
                return original.execute(sql(query)).fetchone()[0]
        try:
            for table, frame in tables.items():
                original.register(table, frame)
            query = ([('movie_info', ['movie_id'], [0], []),
                      ('movie_companies', ['movie_id'], [0], [])], ['movie'], [2])
            base = Base()
            bridge = ImdbPKBridge(base, tables)
            self.assertEqual(bridge.estimate(query), original.execute(sql(query)).fetchone()[0])
            self.assertEqual(base.query_size, 3)
            tables['movie_info'].loc[0, 'movie_id'] = 999
            with self.assertRaisesRegex(ValueError, 'would change cardinality'):
                ImdbPKBridge(base, tables)
        finally:
            original.close()


if __name__ == '__main__':
    unittest.main()
