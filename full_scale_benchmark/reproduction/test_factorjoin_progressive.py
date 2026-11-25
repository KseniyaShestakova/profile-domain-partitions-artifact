"""Check cache isolation, intermediate reuse and exceptional cleanup."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from factorjoin_progressive import Reuse


class BN:
    def __init__(self): self.calls=0
    def query(self,conditions):
        self.calls+=1
        return conditions['value']
    def query_id_prob(self,conditions,keys):
        self.calls+=1
        return list(keys),np.array([conditions['value'],2.])


class Model:
    def __init__(self):
        self.bns={'a':BN()}
        self.table_buckets={'a':object()}
        self.calls=0
    def eliminate_one_key_group(self,tables,group,factors,keys):
        self.calls+=1
        factors['a']=SimpleNamespace(pdfs=factors['a'].pdfs*2,variables=['remaining'],equivalent_variables=['remaining'])
        return None


class Tests(unittest.TestCase):
    def test_mutable_metadata_and_predicate_identity(self):
        model=Model();bn=model.bns['a']
        with Reuse(model).active():
            keys,values=bn.query_id_prob({'value':3},['key'])
            keys[0]='mutated'
            self.assertEqual(bn.query_id_prob({'value':3},['key'])[0],['key'])
            self.assertEqual(bn.query_id_prob({'value':4},['key'])[1][0],4)
            self.assertEqual(bn.calls,2)
        with Reuse(model).active(): bn.query_id_prob({'value':3},['key'])
        self.assertEqual(bn.calls,3)

    def test_intermediate_factor_reuse(self):
        model=Model()
        source=SimpleNamespace(pdfs=np.array([1.,2.]),variables=['key'],equivalent_variables=['key'])
        session=Reuse(model)
        with session.active():
            first={'a':source};second={'a':source}
            model.eliminate_one_key_group(['a'],'key',first,{'key':{'a':'column'}})
            model.eliminate_one_key_group(['a'],'key',second,{'key':{'a':'column'}})
            np.testing.assert_array_equal(first['a'].pdfs,second['a'].pdfs)
            self.assertEqual(model.calls,1)
            self.assertEqual(session.stats['elimination_reuses'],1)
            second['a'].variables[0]='changed'
            self.assertEqual(first['a'].variables,['remaining'])

    def test_exception_restores_upstream_methods(self):
        model=Model();bn=model.bns['a']
        with self.assertRaises(RuntimeError):
            with Reuse(model).active():
                bn.query({'value':1})
                raise RuntimeError('failed subplan')
        self.assertNotIn('query',bn.__dict__)
        self.assertNotIn('query_id_prob',bn.__dict__)
        self.assertNotIn('eliminate_one_key_group',model.__dict__)
        self.assertEqual(bn.query({'value':2}),2)


if __name__=='__main__': unittest.main()
