"""Independent numerical checks of spectral envelopes and bag-valued certificates."""
from spectral_refinements import *


def main():
    rng=np.random.default_rng(78123);modes={};max_ratio=0.
    for trial in range(45):
        shape=(int(rng.integers(2,17)),int(rng.integers(2,17))) if trial<35 else (140,150)
        C=rng.integers(0,6,shape).astype(float);C[rng.random(shape)<.85]=0
        # Nonuniform compression weights also exercise the unseen-key basis.
        left=rng.random(shape[0]);right=rng.random(shape[1])
        bound,meta=norm_upper(sparse.csr_matrix(C),left,right)
        exact=float(svdvals(C-np.outer(left,right))[0])
        assert bound+1e-9*max(1,exact)>=exact,(bound,exact)
        modes[meta['mode']]=modes.get(meta['mode'],0)+1
        max_ratio=max(max_ratio,bound/exact)
    cfg=(2,'test');checked=0
    for trial in range(40):
        ds=Dataset.__new__(Dataset);ds.name='synthetic';ds.db=duckdb.connect(':memory:')
        ds.factor_cache={};ds.stat_cache={};ds.keys={'x':np.arange(5),'y':np.arange(4)}
        ds.maps={cfg:{'x':np.array([0,0,1,1,1]),'y':np.array([0,1,1,1])}}
        ds.sizes={cfg:{d:np.bincount(v).astype(float) for d,v in ds.maps[cfg].items()}}
        scopes=[(0,),(0,1),(1,)] if trial<20 else [(0,1),(0,1),(0,),(1,)]
        atoms=[];arrays=[]
        for i,axes in enumerate(scopes):
            shape=tuple([5,4][a] for a in axes);f=rng.integers(0,5,shape);arrays.append(f)
            rows=[]
            for cell in np.ndindex(shape):rows.extend([cell]*int(f[cell]))
            cols=tuple('xy'[a] for a in axes)
            ds.db.register('t'+str(i),pd.DataFrame(rows,columns=cols).astype({c:'int64' for c in cols}))
            atoms.append(Atom('t'+str(i),cols,cols,(),axes))
        before=certificate(ds,atoms,['x','y'],cfg)
        audit=SpectralAudit(ds);after=audit.certificate(atoms,['x','y'],cfg)
        truth=sum(float(np.prod([f[tuple(z[a] for a in axes)] for f,axes in zip(arrays,scopes)]))
                  for z in itertools.product(range(5),range(4)))
        assert np.isclose(after['bound_boundary_recomputed'],before['bound_boundary'])
        assert after['bound_spectral_boundary']<=before['bound_boundary']+1e-8
        assert after['bound_spectral_structural']<=before['bound_structural']+1e-8
        assert abs(truth-before['estimate'])<=after['bound_spectral_structural']+1e-8
        # Independently enumerate all orders, all cells, and dense full-grid slices.
        brute=0.
        for cell in itertools.product(range(2),repeat=2):
            keys=[np.flatnonzero(ds.maps[cfg][d]==cell[a]) for a,d in enumerate(['x','y'])]
            grids=list(itertools.product(*keys));n=len(grids)
            values=np.array([[f[tuple(z[a] for a in axes)] for f,axes in zip(arrays,scopes)] for z in grids])
            mu=values.mean(0);hi=values.max(0);lo=values.min(0);second=(values**2).mean(0)
            best=np.inf
            for order in itertools.permutations(range(len(atoms))):
                val=0.
                for pos,i in enumerate(order):
                    suffix=order[pos+1:];future={a for j in suffix for a in scopes[j]}
                    boundary=set(scopes[i])&future
                    groups={}
                    for row,z in enumerate(grids):groups.setdefault(tuple(z[a] for a in sorted(boundary)),[]).append(values[row,i])
                    d=np.mean([abs(np.mean(v)-mu[i]) for v in groups.values()])/2
                    local=d*(np.prod(hi[list(suffix)])-np.prod(lo[list(suffix)]))
                    if len(boundary)==2:
                        D=values[:,i].reshape(len(keys[0]),len(keys[1]))-mu[i]
                        tau=svdvals(D)[0]/np.sqrt(n)
                        rank=1
                        for j in suffix:
                            if len(scopes[j])==2:
                                M=values[:,j].reshape(len(keys[0]),len(keys[1]))
                                rank*=min(np.count_nonzero(np.any(M!=0,axis=0)),np.count_nonzero(np.any(M!=0,axis=1)))
                        rank=min(rank,len(keys[0]),len(keys[1]))
                        U=min([1.]+[second[j]/hi[j]**2 if hi[j] else 0 for j in suffix])
                        if all(len(scopes[j])==1 for j in suffix):
                            if all(hi[j]>0 for j in suffix):
                                U=min(U,float(np.mean(np.prod(values[:,list(suffix)]/hi[list(suffix)],axis=1)**2)))
                            else:U=0.
                        local=min(local,np.prod(hi[list(suffix)])*tau*np.sqrt(rank*U))
                    val+=np.prod(mu[list(order[:pos])])*local
                best=min(best,val)
            brute+=n*best
        assert np.isclose(brute,after['bound_spectral_boundary'],rtol=1e-9,atol=1e-8),(brute,after)
        checked+=1;ds.db.close()
    result=dict(norm_cases=45,norm_modes=modes,max_norm_upper_over_exact=max_ratio,
                random_bag_queries=checked,checks='Dense norms below envelopes; compressed DP equals independent dense exhaustive orders; true errors covered; monotone refinement')
    for dataset in ['stats','financial','imdb']:
        file=DEST/f'{dataset}_queries.json'
        if not file.exists():continue
        original=json.loads((OUT/f'{dataset}_summary.json').read_text())
        current=json.loads((DEST/f'{dataset}_meta.json').read_text())
        assert current['maps_sha256']==original['maps_sha256']
        for kind in ['queries','pairs']:
            rows=json.loads((DEST/f'{dataset}_{kind}.json').read_text())
            for r in rows:
                tol=1e-8*max(1,r['truth'],r['estimate'])
                assert r['absolute_error']<=r['bound_refined']+tol
                assert r['bound_refined']<=r['bound_best']+tol
            result[dataset+'_'+kind]=len(rows)
    (DEST/'verification.json').write_text(json.dumps(result,indent=2))
    print(result)


if __name__=='__main__':main()
