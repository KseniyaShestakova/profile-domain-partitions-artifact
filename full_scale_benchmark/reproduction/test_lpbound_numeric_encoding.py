"""Semantic contracts for exact ordered-domain encoding, including absent literals."""
import unittest
import numpy as np
import pandas as pd
from lpbound_numeric_encoding import RankEncoding


class NumericEncodingContracts(unittest.TestCase):
    def test_comparisons_nulls_and_adjacent_floats(self):
        values=[-5.25,-.1,0.,.1,np.nextafter(.1,np.inf),17.5,np.nan]
        tables={'t':pd.DataFrame({'x':values})}
        encoding=RankEncoding(tables,{})
        encoded=encoding.encode_tables(tables)['t']['x']
        self.assertTrue(encoded.isna().equals(tables['t']['x'].isna()))
        for threshold in [-100.,-5.25,-.2,-.1,-0.,.05,.1,np.nextafter(.1,np.inf),1.,17.5,100.]:
            for op in [np.equal,np.not_equal,np.less,np.less_equal,np.greater,np.greater_equal]:
                expected=op(tables['t']['x'],threshold).fillna(False)
                expected[tables['t']['x'].isna()]=False
                actual=op(encoded,encoding.literal('t','x',threshold)).fillna(False)
                np.testing.assert_array_equal(expected.to_numpy(dtype=bool),actual.to_numpy(dtype=bool))
        self.assertNotEqual(encoding.literal('t','x',.1),encoding.literal('t','x',np.nextafter(.1,np.inf)))

    def test_shared_join_dictionary_and_duplicate_rows(self):
        tables={'a':pd.DataFrame({'k':[.1,.1,2.,np.nan]}),'b':pd.DataFrame({'k':[-1.,.1,3.]})}
        encoding=RankEncoding(tables,{'role':[('a','k'),('b','k')]})
        converted=encoding.encode_tables(tables)
        self.assertEqual(encoding.columns['a','k'],encoding.columns['b','k'])
        for x in tables['a']['k'].dropna():
            for y in tables['b']['k']:
                self.assertEqual(x==y,encoding.literal('a','k',x)==encoding.literal('b','k',y))
        self.assertEqual(converted['a']['k'].iloc[0],converted['a']['k'].iloc[1])

    def test_empty_column_and_unknown_literal(self):
        encoding=RankEncoding({'t':pd.DataFrame({'x':[np.nan]})},{})
        self.assertEqual(encoding.literal('t','x',-100.),1)
        self.assertTrue(encoding.encode_tables({'t':pd.DataFrame({'x':[np.nan]})})['t']['x'].isna().all())


if __name__=='__main__':unittest.main()
