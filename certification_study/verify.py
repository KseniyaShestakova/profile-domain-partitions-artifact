"""Independent small-instance checks and saved-result consistency checks."""
from pathlib import Path
import argparse
import itertools
import json
import numpy as np
import pandas as pd
import duckdb
from run import Dataset, Atom, certificate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,default=Path(__file__).parent)
    args=parser.parse_args()
    rng=np.random.default_rng(731)
    for trial in range(60):
        ds=Dataset.__new__(Dataset)
        ds.db=duckdb.connect(':memory:')
        ds.factor_cache={};ds.stat_cache={}
        ds.keys={'x':np.arange(4),'y':np.arange(3)}
        cfg=(2,'test');ds.maps={cfg:{'x':np.array([0,0,1,1]),'y':np.array([0,1,1])}}
        ds.sizes={cfg:{d:np.bincount(v).astype(float) for d,v in ds.maps[cfg].items()}}
        scopes=[(0,),(0,1),(1,),(0,)]
        arrays=[];atoms=[]
        for i,axes in enumerate(scopes):
            shape=tuple([4,3][a] for a in axes);f=rng.integers(0,5,shape);arrays.append(f)
            records=[]
            for coordinate in np.ndindex(shape):records.extend([coordinate]*int(f[coordinate]))
            cols=tuple('xy'[a] for a in axes)
            frame=pd.DataFrame(records,columns=cols).astype({c:'int64' for c in cols})
            ds.db.register('t'+str(i),frame)
            atoms.append(Atom('t'+str(i),cols,cols,(),axes))
        r=certificate(ds,atoms,['x','y'],cfg)
        truth=sum(float(np.prod([f[tuple(z[a] for a in axes)] for f,axes in zip(arrays,scopes)]))
                  for z in itertools.product(range(4),range(3)))
        assert abs(truth-r['estimate'])<=r['bound_structural']+1e-8
        brute_boundary=0.
        for b in itertools.product(range(2),range(2)):
            domains=[np.flatnonzero(ds.maps[cfg][d]==b[a]) for a,d in enumerate(['x','y'])]
            grid=list(itertools.product(*domains));values=np.array([[f[tuple(z[a] for a in axes)] for f,axes in zip(arrays,scopes)] for z in grid])
            mu=values.mean(axis=0);hi=values.max(axis=0);lo=values.min(axis=0)
            best=np.inf
            for order in itertools.permutations(range(4)):
                total=0.
                for pos,i in enumerate(order):
                    future={a for j in order[pos+1:] for a in scopes[j]}
                    boundary=[a for a in scopes[i] if a in future]
                    groups={}
                    for row,z in enumerate(grid):groups.setdefault(tuple(z[a] for a in boundary),[]).append(values[row,i])
                    discrepancy=np.mean([abs(np.mean(v)-mu[i]) for v in groups.values()])/2
                    total+=np.prod(mu[list(order[:pos])])*discrepancy*(np.prod(hi[list(order[pos+1:])])-np.prod(lo[list(order[pos+1:])]))
                best=min(best,total)
            brute_boundary+=len(grid)*best
        assert np.isclose(brute_boundary,r['bound_boundary'],rtol=1e-10,atol=1e-9)
        ds.db.close()
    root=args.input
    counts={}
    for dataset in ['stats','imdb','financial']:
        for kind in ['queries','pairs']:
            rows=json.loads((root/f'{dataset}_{kind}.json').read_text())
            for r in rows:
                tolerance=1e-8*max(1,r['truth'],r['estimate'],r['bound_best'])
                assert r['absolute_error']<=r['bound_best']+tolerance
            counts[dataset+'_'+kind]=len(rows)
    result=dict(random_multitable_instances=60,checks='Boundary subset DP equals exhaustive atom-order minimization; true counts lie within structural bounds; all saved certificates satisfy bounds within float64 tolerance',records=counts)
    (root/'verification.json').write_text(json.dumps(result,indent=2))
    print(result)


if __name__=='__main__':
    main()
