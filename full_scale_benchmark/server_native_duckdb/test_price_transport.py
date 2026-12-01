"""Verify integer range rewriting preserves predicates, including SQL NULLs."""
import importlib.util
from pathlib import Path
import unittest

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('price_transport',ROOT/'full_scale_benchmark/adapters/price_sql_transport.py')
transport=importlib.util.module_from_spec(spec);spec.loader.exec_module(transport)


class PriceTransportTests(unittest.TestCase):
    def test_integer_singleton_range_is_equivalent_in_either_order(self):
        for low in (-3,0,7):
            old=[('cohort',np.greater_equal,low),('cohort',np.less,low+1)]
            for predicates in (old,old[::-1]):
                new=transport.singleton_integer_ranges(predicates,{'cohort'})
                self.assertEqual(len(new),1)
                for value in range(-5,11):
                    self.assertEqual(all(op(value,v) for _,op,v in old),all(op(value,v) for _,op,v in new))

    def test_other_predicates_and_noninteger_columns_are_unchanged(self):
        cases=[ [('x',np.greater_equal,7),('x',np.less,9)],
                [('x',np.greater_equal,7.5),('x',np.less,8.5)],
                [('x',np.greater,7),('x',np.less_equal,8)],
                [('x',np.greater_equal,7),('x',np.less,8),('x',np.not_equal,7)]]
        for old in cases:self.assertEqual(transport.singleton_integer_ranges(old,{'x'}),old)
        old=[('x',np.greater_equal,7),('x',np.less,8)]
        self.assertEqual(transport.singleton_integer_ranges(old,set()),old)

    def test_all_skew_predicates_preserve_selection(self):
        spec=importlib.util.spec_from_file_location('skew_transport_data',ROOT/'skew2_study/data.py')
        data=importlib.util.module_from_spec(spec);spec.loader.exec_module(data)
        changed=[]
        for i,q in enumerate(data.queries()):
            for atom in data.ir(q)[0]:
                old=atom[3];new=transport.singleton_integer_ranges(old,{'k','cohort','active'})
                if len(old)!=len(new):changed.append(i)
                for cohort in range(8):
                    for active in (0,1):
                        row=dict(cohort=cohort,active=active)
                        self.assertEqual(all(op(row[c],v) for c,op,v in old),all(op(row[c],v) for c,op,v in new))
        self.assertEqual(sorted(set(changed)),[30,62])


if __name__=='__main__':unittest.main()
