"""Index treatments keep bag semantics and the native CE override contract."""
import json
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_duckdb.connection import Connection
from native_duckdb.indexed_executor import definitions, build_indexes
from native_optimizer import verify_plan


class IndexedTests(unittest.TestCase):
    def test_all_catalogs_and_unique_key_validation(self):
        for dataset, counts in [('stats', (8, 20)), ('financial', (8, 16)), ('imdb_full', (1, 6))]:
            for mode, count in zip(('pk', 'pk_fk'), counts):
                with self.subTest(dataset=dataset, mode=mode):
                    db=Connection(os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'])
                    try:
                        columns={}
                        for d in definitions(dataset,'pk_fk'):
                            columns.setdefault(d['table'],{})[d['column']]=d['unique']
                        for table, cols in columns.items():
                            expr=', '.join(('i' if unique else 'i%7')+' AS "'+c+'"' for c,unique in cols.items())
                            db.query(f'CREATE TABLE "{table}" AS SELECT {expr} FROM range(100) t(i)')
                        result=build_indexes(db,dataset,mode)
                        self.assertEqual(len(result['indexes']),count)
                        self.assertTrue(result['catalog_verified'])
                    finally:
                        db.close()

    def test_indexed_join_consumes_estimates_and_preserves_count(self):
        db=Connection(os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'])
        try:
            db.query('CREATE TABLE title AS SELECT i AS id FROM range(20000) t(i)')
            db.query('CREATE TABLE movie_info AS SELECT i%20000 AS movie_id FROM range(40000) t(i)')
            db.query('CREATE UNIQUE INDEX title_pk ON title(id)')
            db.query('CREATE INDEX info_fk ON movie_info(movie_id)')
            db.query('ANALYZE')
            estimates={('title',):17,('movie_info',):31,('movie_info','title'):91}
            statement='SELECT count(*) FROM title, movie_info WHERE title.id=movie_info.movie_id AND title.id=7'
            db.install(estimates)
            plan=json.loads(db.query('EXPLAIN (FORMAT JSON) '+statement)[0][1])
            self.assertTrue(verify_plan(plan,estimates))
            self.assertTrue(db.trace())
            self.assertEqual(int(db.query(statement)[0][0]),2)
            # Actual execution evidence for a selective ART scan on this engine.
            db.install({})
            analyzed=db.query('EXPLAIN ANALYZE SELECT * FROM title WHERE id=7')[0][1]
            self.assertIn('Index Scan',analyzed)
        finally:
            db.close()

    def test_invalid_pk_is_rejected(self):
        db=Connection(os.environ['CARDEST_NATIVE_DUCKDB_LIBRARY'])
        try:
            db.query('CREATE TABLE title AS SELECT 1 AS id FROM range(2)')
            with self.assertRaisesRegex(AssertionError,'Invalid primary key'):
                build_indexes(db,'imdb_full','pk')
        finally:
            db.close()


if __name__=='__main__':unittest.main()
