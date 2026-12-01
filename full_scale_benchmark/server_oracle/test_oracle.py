import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE),str(ROOT/'full_scale_benchmark'),str(ROOT/'full_scale_benchmark/reproduction')]
import numpy as np
import duckdb
from contracts import digest,query_identity,sql_identity,exact_integer
from counts import ExactCounts
from common import sql,subset


class Database:
    def __init__(self):self.connection=duckdb.connect();self.connection.execute('SET threads=1')
    def install(self,values):assert not values
    def query(self,statement):return self.connection.execute(statement).fetchall()
    def interrupt(self):self.connection.interrupt()


class OracleTests(unittest.TestCase):
    def test_sql_identity_includes_filters_and_equality_closure(self):
        q=([('r',['k'],[0],[('x',np.greater_equal,7)]),('s',['k'],[0],[]),('t',['k'],[0],[])],['key'],[3])
        statement='SELECT COUNT(*) FROM t c, r a, s b WHERE c.k=b.k AND a.k=b.k AND a.x >= 7'
        self.assertEqual(digest(query_identity(q)),digest(sql_identity(statement)))
        self.assertEqual(digest(query_identity(subset(q,5))),digest(sql_identity(statement,{'r','t'})))
        self.assertNotEqual(digest(sql_identity(statement)),digest(sql_identity(statement.replace('>= 7','> 7'))))

    def test_timestamp_identity_matches_numeric_ir(self):
        value=float(np.datetime64('2014-09-11 08:55:52','us').astype(np.int64))
        q=([('badges',[],[],[('Date',np.less_equal,value)])],[],[])
        self.assertEqual(digest(query_identity(q)),digest(sql_identity("SELECT COUNT(*) FROM badges b WHERE b.date <= '2014-09-11 08:55:52'::timestamp")))

    def test_exact_counts_nulls_composite_joins_and_candidate_validation(self):
        db=Database();db.query('CREATE TABLE r(k INTEGER,j INTEGER,x INTEGER)');db.query('CREATE TABLE s(k INTEGER,j INTEGER,x INTEGER)')
        db.query('INSERT INTO r VALUES (1,1,7),(1,2,8),(1,2,8),(NULL,2,7),(2,NULL,7)')
        db.query('INSERT INTO s VALUES (1,2,8),(1,2,9),(NULL,2,7),(2,NULL,7)')
        join=([('r',['k','j'],[0,1],[]),('s',['k','j'],[0,1],[])],['k','j'],[2,2])
        key=digest(query_identity(join))
        with tempfile.TemporaryDirectory() as directory:
            counter=ExactCounts(db,Path(directory),'data', {key:[dict(value=4,label='matching'),dict(value=999,label='wrong')]})
            value,receipt=counter.count(join);self.assertEqual(value,4);self.assertEqual(receipt['source'],'published_validated')
            wrong=([('r',['k'],[0],[]),('s',['k'],[0],[])],['k'],[2]);other=digest(query_identity(wrong))
            counter.published[other]=[dict(value=-1)]
            value,receipt=counter.count(wrong);self.assertEqual(value,int(db.query(sql(wrong))[0][0]));self.assertEqual(receipt['source'],'recomputed_inconsistent_published')
            # Removing the unpaired binding must retain NULL-key singleton rows.
            singleton=subset(join,1);self.assertEqual(counter.count(singleton)[0],5)
            _,receipt=counter.count(join);self.assertTrue(receipt['cache_hit'])
            p=Path(receipt['path']);p.write_text(p.read_text().replace('"value": 4','"value": 5',1))
            with self.assertRaises(ValueError):counter.count(join)
            counter.close()
        db.connection.close()

    def test_integer_abi_guard(self):
        self.assertEqual(exact_integer(1612423052492),1612423052492)
        for value in (-1,2**53+1,2**63):
            with self.assertRaises(ValueError):exact_integer(value)

    def test_large_exact_bag_product_without_materializing_raw_join(self):
        db=Database();db.query('CREATE TABLE a AS SELECT 1 AS k FROM range(10001)');db.query('CREATE TABLE b AS SELECT 1 AS k FROM range(10001)');db.query('CREATE TABLE c AS SELECT 1 AS k FROM range(10001)')
        q=([(t,['k'],[0],[]) for t in ('a','b','c')],['key'],[3])
        with tempfile.TemporaryDirectory() as folder:
            count=ExactCounts(db,folder,'data',{});self.assertEqual(count.count(q)[0],10001**3);count.close()
        db.connection.close()


if __name__=='__main__':unittest.main()
