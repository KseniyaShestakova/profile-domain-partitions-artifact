"""Adapter contracts: original return-1 sentinels and temporary metadata views."""
import unittest
from types import SimpleNamespace
from factorjoin_bridge import estimate


class FactorJoinBridgeContracts(unittest.TestCase):
    def test_parser_rejection_returns_one_without_inference(self):
        model=SimpleNamespace(parse_query_simple=lambda _: (None,None,None,None))
        self.assertEqual(estimate(model,'query',singleton_table='t'),1.)
        self.assertEqual(estimate(model,'query'),1.)

    def test_decoder_rejection_returns_one_without_mutating_predicates(self):
        predicates={'x':[1,2]}
        def decode(query):
            query.clear()
            return None,None
        model=SimpleNamespace(parse_query_simple=lambda _: ({'t':'t'},{'t':predicates},[],{}),
                              bns={'t':SimpleNamespace(query_decoding=decode)})
        self.assertEqual(estimate(model,'query'),1.)
        self.assertEqual(predicates,{'x':[1,2]})

    def test_pair_view_restored_after_success_and_exception(self):
        original=object();pair=object()
        model=SimpleNamespace(parse_query_simple=lambda _: ({'t':'t'},{},[],{'t':{'a','b'}}),
                              table_buckets={'t':original})
        def infer(_):
            self.assertIs(model.table_buckets['t'],pair)
            return 42
        model.get_cardinality_bound_one=infer
        views={('t',('a','b')):pair}
        self.assertEqual(estimate(model,'query',pair_views=views),42)
        self.assertIs(model.table_buckets['t'],original)
        model.get_cardinality_bound_one=lambda _: 1/0
        with self.assertRaises(ZeroDivisionError):estimate(model,'query',pair_views=views)
        self.assertIs(model.table_buckets['t'],original)


if __name__=='__main__':unittest.main()
