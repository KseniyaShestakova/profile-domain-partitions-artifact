"""Semantic checks for the shared optimizer and the native session interface."""
import tempfile
from pathlib import Path
import unittest
import duckdb
import numpy as np
import pandas as pd
from common import full,sql,subset,query_text
import optimizer
from adapters.local import Ours,WanderJoin

class Contract(unittest.TestCase):
    def setUp(self):
        self.tables={'r':pd.DataFrame({'k':[1,1,2],'v':[2,3,4]}),'s':pd.DataFrame({'k':[1,1,1,3]})}
        self.domains={'k':[('r','k'),('s','k')]}
        self.query=([('r',['k'],[0],[('v',np.greater_equal,2)]),('s',['k'],[0],[])],['k'],[2])
        self.db=duckdb.connect()
        for t,df in self.tables.items():self.db.register(t,df)
    def test_bag_semantics_and_optimizer(self):
        self.assertEqual(self.db.execute(sql(self.query)).fetchone()[0],6)
        db=self.db
        class Exact:
            def estimate(self,q):return db.execute(sql(q)).fetchone()[0]
        result=optimizer.execute(self.db,self.query,Exact(),6,5)
        self.assertEqual(result['status'],'ok');self.assertEqual(result['estimator_calls'],3)
    def test_legacy_identifier_and_equality_mapping(self):
        from adapters.learned import Names,legacy_sql
        tables={'order':pd.DataFrame({'Date':[1,1,2]}),'parent':pd.DataFrame({'Id':[1,2]}),'child':pd.DataFrame({'Id':[1,1,3]})}
        query=([('order',['Date'],[0],[]),('child',['Id'],[0],[]),('parent',['Id'],[0],[])],['key'],[3])
        names=Names(tables);mapped,_=names.data(tables,{})
        db=duckdb.connect()
        for t,df in tables.items():db.register(t,df)
        expected=db.execute(sql(query)).fetchone()[0]
        for t,df in mapped.items():db.register(t,df)
        result=db.execute(legacy_sql(names.query(query),{(names.tables['parent'],names.columns['parent']['Id'])})).fetchone()[0]
        self.assertEqual(expected,result)

    def test_physical_join_order(self):
        db=duckdb.connect()
        for table,df in self.tables.items():
            db.register('frame',df);db.execute('CREATE TABLE '+table+' AS SELECT * FROM frame');db.unregister('frame')
        class Exact:
            def estimate(self,q):return db.execute(sql(q)).fetchone()[0]
        result=optimizer.execute(db,self.query,Exact(),6,5)
        self.assertTrue(result['physical_order_verified'])
        empty=([('r',['k'],[0],[('v',np.less,0)]),('s',['k'],[0],[])],['k'],[2])
        self.assertEqual(optimizer.execute(db,empty,Exact(),0,5)['status'],'ok')

    def test_optimizer_skips_unsupported_candidates(self):
        query=([('r',['k'],[0],[]),('s',['k'],[0],[]),('p',['k'],[0],[])],['k'],[3])
        def estimate(q):
            if {atom[0] for atom in q[0]}=={'r','s'}:raise NotImplementedError('missing relationship')
            return len(q[0])
        order,calls,unavailable=optimizer.choose(query,estimate)
        self.assertIn(2,order[:2]);self.assertEqual(calls,7)
        self.assertEqual(unavailable[0]['mask'],3)

    def test_exact_membership_acceleration(self):
        from adapters.membership import isin
        rng=np.random.default_rng(19)
        examples=[(rng.integers(-1000,2000,100000),rng.integers(-1000,2000,1000)),
                  (np.array([1.,2.,1.,-3.]),np.array([-3.,1.])),
                  (np.array([1.2,2.3,np.nan]),np.array([1.2,np.nan])),
                  (np.array([1.,np.inf]),np.array([1.,np.inf])),
                  (np.array([1,10**12]),np.array([1])),
                  (np.array(['a','b']),np.array(['b'])),(np.array([1,2]),np.array([]))]
        for values,tests in examples:
            for invert in (False,True):
                np.testing.assert_array_equal(isin(values,tests,invert=invert),np.isin(values,tests,invert=invert))

    def test_factorjoin_binning_equivalence(self):
        import sys,copy
        from common import ROOT
        sys.path.insert(0,str(ROOT/'certification_50pct/FactorJoin'))
        import Join_scheme.binning as binning
        from adapters.membership import NumpyMembership
        rng=np.random.default_rng(7)
        data={'r':rng.integers(0,64,5000).astype(float),'s':rng.integers(0,64,4000).astype(float),'pk':np.arange(64,dtype=float)}
        rates={key:1. for key in data};original=binning.np
        try:
            before,group_a=binning.greedy_bucketize(copy.deepcopy(data),rates,8,['pk'])
            binning.np=NumpyMembership()
            after,group_b=binning.greedy_bucketize(copy.deepcopy(data),rates,8,['pk'])
            self.assertEqual(len(group_a.bins),len(group_b.bins))
            for a,b in zip(group_a.bins,group_b.bins):np.testing.assert_array_equal(a,b)
            for key in before:np.testing.assert_array_equal(before[key],after[key])
            for key in group_a.buckets:
                for name in ('bin_means','bin_modes','bin_vars'):
                    np.testing.assert_array_equal(getattr(group_a.buckets[key],name),getattr(group_b.buckets[key],name))
        finally:binning.np=original

    def test_subquery_keeps_null_rows_without_a_join(self):
        tables={'r':pd.DataFrame({'k':[1.,np.nan,2.]}),'s':pd.DataFrame({'k':[1.,3.]})}
        query=([('r',['k'],[0],[]),('s',['k'],[0],[])],['k'],[2])
        single=subset(query,1)
        self.assertEqual(single[0][0][1],[]);self.assertEqual(single[1],[])
        with tempfile.TemporaryDirectory() as d:
            engine=Ours(tables,{'k':[('r','k'),('s','k')]},{'r':[],'s':[]},Path(d),{'seed':17})
            try:
                self.assertAlmostEqual(engine.estimate(single),3.)
                self.assertAlmostEqual(engine.estimate(query),1.)
            finally:engine.close()

    def test_lp_singleton_bound_and_empty_domain(self):
        from adapters.lpbound import Estimator
        from run_one import adapter
        self.assertIs(adapter('lpbound'),Estimator)
        from adapters.learned import Names
        tables={'r':pd.DataFrame({'k':[1.,np.nan,2.]})}
        engine=Estimator.__new__(Estimator);engine.names=Names(tables)
        engine.table_sizes={'tablea':3};engine.guards={('tablea','colaa'):(1.,2.,[1.,2.])}
        self.assertEqual(engine.estimate(([('r',[],[],[])],[],[])),3.)
        self.assertEqual(engine.estimate(([('r',[],[],[('k',np.equal,999.)])],[],[])),0.)

    def test_native_session(self):
        with tempfile.TemporaryDirectory() as d:
            engine=Ours(self.tables,self.domains,{'r':[],'s':[]},Path(d),{'seed':17})
            try:
                self.assertAlmostEqual(engine.estimate(self.query),6)
                self.assertAlmostEqual(engine.estimate(subset(self.query,1)),3)
                self.assertAlmostEqual(engine.estimate(self.query),6)
            finally:engine.close()
    def test_walk_failure_and_multiplicity(self):
        with tempfile.TemporaryDirectory() as d:
            engine=WanderJoin(self.tables,self.domains,{},Path(d),{'walks':20000,'seed':17})
            self.assertLess(abs(engine.estimate(self.query)-6),.2)
            zero=([('r',['k'],[0],[('v',np.less,0)]),('s',['k'],[0],[])],['k'],[2])
            self.assertEqual(engine.estimate(zero),0)

if __name__=='__main__':unittest.main()
