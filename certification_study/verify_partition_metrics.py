"""Check second-order diagnostics against direct dense expansion."""
from partition_metric_audit import *


def main():
    rng=np.random.default_rng(2041);cfg=(2,'test')
    for trial in range(40):
        ds=Dataset.__new__(Dataset);ds.db=duckdb.connect(':memory:')
        ds.factor_cache={};ds.stat_cache={};ds.keys={'x':np.arange(5),'y':np.arange(4)}
        ds.maps={cfg:{'x':np.array([0,0,1,1,1]),'y':np.array([0,1,1,1])}}
        ds.sizes={cfg:{d:np.bincount(v).astype(float) for d,v in ds.maps[cfg].items()}}
        scopes=[(0,),(0,1),(1,),(0,)]
        arrays=[];atoms=[]
        for i,axes in enumerate(scopes):
            f=rng.integers(0,5,tuple([5,4][a] for a in axes));arrays.append(f)
            rows=[]
            for z in np.ndindex(f.shape):rows.extend([z]*int(f[z]))
            cols=tuple('xy'[a] for a in axes)
            ds.db.register('t'+str(i),pd.DataFrame(rows,columns=cols).astype({c:'int64' for c in cols}))
            atoms.append(Atom('t'+str(i),cols,cols,(),axes))
        value=Moments(ds).compute(atoms,['x','y'],cfg)
        dense=absolute=0.
        for cell in itertools.product(range(2),repeat=2):
            keys=[np.flatnonzero(ds.maps[cfg][d]==cell[a]) for a,d in enumerate(['x','y'])]
            grid=list(itertools.product(*keys))
            vals=np.array([[f[tuple(z[a] for a in axes)] for f,axes in zip(arrays,scopes)] for z in grid])
            mu=vals.mean(0);e=vals-mu
            for i,j in itertools.combinations(range(4),2):
                term=len(grid)*np.mean(e[:,i]*e[:,j])*np.prod([mu[k] for k in range(4) if k not in [i,j]])
                dense+=term;absolute+=abs(term)
        assert np.isclose(value['second_order_signed'],dense,atol=1e-8)
        assert np.isclose(value['second_order_absolute'],absolute,atol=1e-8)
        ds.db.close()
    # A limitation, not an implementation failure: pure three-way interaction.
    f=np.array([[2,2,0,0],[2,0,2,0],[2,0,0,2]],float)
    centered=f-f.mean(1)[:,None]
    pairwise=sum(np.dot(centered[i],centered[j])*f.mean(1)[3-i-j] for i,j in itertools.combinations(range(3),2))
    actual=np.prod(f,axis=0).sum()-4*np.prod(f.mean(1))
    assert pairwise==0 and actual==4
    result=dict(random_dense_checks=40,pure_third_order_example=dict(pairwise_score=pairwise,actual_error=actual),
                scope='Checks numerical implementation and demonstrates why score is not an error bound')
    (DEST/'verification.json').write_text(json.dumps(result,indent=2))
    print(result)


if __name__=='__main__':main()
