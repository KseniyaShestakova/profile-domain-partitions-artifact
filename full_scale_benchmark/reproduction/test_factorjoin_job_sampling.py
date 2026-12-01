"""Regression checks for original JOB SQL parsing and native prefix ordering."""
import sys
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
sys.path.insert(0,str(ROOT/'certification_50pct/FactorJoin'))
from factorjoin_job_sampling import install_sqlparse_compatibility,progressive_pairs
install_sqlparse_compatibility()
from Sampling.get_query_binned_cards import get_binned_sqls
from optimizer import connected


class Tests(unittest.TestCase):
    equivalent={'title.id':{'title.id','movie_info.movie_id','cast_info.movie_id'}}

    def test_local_filters_exclude_join_conditions(self):
        query='SELECT COUNT(*) FROM title AS a, movie_info AS b WHERE a.id=b.movie_id AND a.production_year>=2000 AND b.info_type_id=1'
        aliases,columns,statements=get_binned_sqls(query,self.equivalent,1.0)
        self.assertEqual(len(statements),2)
        by_alias={a[0]:s for a,s in zip(aliases,statements)}
        self.assertIn('a.production_year',by_alias['a'][0])
        self.assertNotIn('b.',by_alias['a'][0])
        self.assertIn('b.info_type_id',by_alias['b'][0])
        self.assertNotIn('a.',by_alias['b'][0])
        self.assertTrue(all(not skip for _,skip in statements))

    def test_singleton_filter(self):
        _,_,statements=get_binned_sqls('SELECT COUNT(*) FROM movie_info AS a WHERE a.info_type_id=1',self.equivalent,1.0)
        self.assertEqual(len(statements),1)
        self.assertIn('movie_info_ss1d0',statements[0][0])
        self.assertIn('a.info_type_id',statements[0][0])

    def test_unfiltered_alias_uses_original_exact_factor(self):
        query='SELECT COUNT(*) FROM title AS a, movie_info AS b WHERE a.id=b.movie_id AND a.production_year>=2000'
        aliases,_,statements=get_binned_sqls(query,self.equivalent,1.0)
        by_alias={a[0]:s for a,s in zip(aliases,statements)}
        self.assertTrue(by_alias['b'][1]);self.assertFalse(by_alias['a'][1])

    def test_progressive_dependencies_precede_consumers(self):
        query=([('a',['id'],[0],[]),('b',['key'],[0],[]),('c',['key'],[0],[]),('d',['key'],[0],[])],['id'],[4])
        masks=sorted(range(1,16),key=lambda m:(bin(m).count('1'),m))
        pairs,joined=progressive_pairs(query,masks)
        seen={1,2,4,8}
        for (left,right),mask in zip(pairs,joined):
            previous=sum(1<<(ord(alias)-97) for alias in right.split())
            self.assertIn(previous,seen);self.assertEqual(previous|(1<<(ord(left)-97)),mask)
            self.assertTrue(connected(query,previous));seen.add(mask)
            # Preserve the first SQL equality anchor while adding later aliases.
            self.assertGreater(ord(left),min(ord(a) for a in right.split()))


if __name__=='__main__': unittest.main()
