"""Small semantic checks before the full exact-factor diagnostic."""
import tempfile
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
from exact_block_partition_comparison import key_factor, block_factor, NativeFactors, dense_reference

def main():
    db=duckdb.connect();db.execute('SET threads=1')
    table=pd.DataFrame({'x':[1.,1.,2.,3.,np.nan,3.],'y':[5.,6.,5.,6.,5.,np.nan],
                        'a':[10.,20.,30.,40.,50.,np.nan]})
    db.register('T',table)
    maps={'x':(np.array([1,2,3]),np.array([0,1,0]),np.array([2,1])),
          'y':(np.array([5,6]),np.array([1,0]),np.array([1,1]))}
    with tempfile.TemporaryDirectory() as tmp:
        sig=dict(table='T',columns=['x','y'],domains=['x','y'],predicates=[('a','greater_equal',20.)])
        identity=key_factor(db,{'T':table},sig,Path(tmp))
        with np.load(Path(tmp)/(identity+'.npz')) as f:a,_=block_factor(db,f['keys'],f['counts'],sig,maps)
        np.testing.assert_array_equal(a,[[2,0],[0,1]])
        scalar=dict(table='T',columns=[],domains=[],predicates=[('a','greater',100.)])
        identity=key_factor(db,{'T':table},scalar,Path(tmp))
        with np.load(Path(tmp)/(identity+'.npz')) as f:z,_=block_factor(db,f['keys'],f['counts'],scalar,maps)
        assert z==0
    native=NativeFactors()
    rng=np.random.RandomState(42)
    for _ in range(20):
        factors=[((0,2),rng.randint(0,4,(3,2)).astype(float)),((1,2),rng.randint(0,4,(4,2)).astype(float)),
                 ((0,),np.array([1.,.5,.25])),((1,),np.ones(4))]
        expected=dense_reference(factors,(3,4,2));got,_,_=native.estimate(factors,1)
        assert np.isclose(got,expected)
    got,_,_=native.estimate([((),np.asarray(0.)),((0,),np.ones(3))],1);assert got==0
    # Disjoint exact keys become a spurious join when placed in one block.
    got,_,_=native.estimate([((0,),np.array([1.])),((0,),np.array([1.])),((0,),np.array([.5]))],1)
    assert got==.5
    db.close();print('Exact SQL/NumPy groups, NULLs, joint scopes, empty factors and native contraction passed.')

if __name__=='__main__':main()
