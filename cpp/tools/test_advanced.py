"""Independent cross-language checks, including ties and sampler coarsening."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[key]='1'
import ctypes as C
import numpy as np
import native_api as native
import advanced_reference as reference
rng=np.random.default_rng(71)
for trial in range(30):
    counts=rng.integers(1,500,size=rng.integers(1,60)).astype(np.uint64)
    budget=int(rng.integers(len(counts),counts.sum()+1));take=np.empty_like(counts)
    native.call('ce_allocate',native.ptr(counts),len(counts),budget,1,native.ptr(take))
    assert np.array_equal(take,reference.allocate(counts,budget))
for n,budget,columns in [(1000,64,2),(1000,1,2),(1000,999,1),(100,100,1),(100,20,0),(0,0,0)]:
    blocks=rng.integers(-1,64,size=(n,columns),dtype=np.int32)
    context=rng.integers(0,10000,size=n,dtype=np.uint32)
    for uniform in (True,False):
        for seed in (0,17,2**63+1):
            a=native.sample(blocks,context,budget,seed,uniform)
            b=reference.sample(blocks,context,budget,seed,uniform)
            assert all(np.array_equal(x,y) for x,y in zip(a,b)),(n,budget,seed)
for protect in (False,True):
    for n in (10,257,3000):
        D=rng.poisson(5,(n,3)).astype(float);P=rng.poisson(2,(n,27)).astype(float)
        a=native.fit(D,P,K=8,rank=6,preserve=True,protect=protect)
        b=reference.fit(D,P,K=8,rank=6,preserve=True,protect=protect)
        assert np.array_equal(a[0],b[0]),(n,protect)
# The vectorized nearest-center reduction preserves strict first-minimum ties.
for clusters in (1, 3, 8, 65):
    D=rng.poisson(5,(137,3)).astype(float)
    P=rng.poisson(2,(137,9)).astype(float)
    projection=rng.normal(size=(12,6))
    Z=reference.embedding(D,P,projection)
    centers=rng.normal(size=(clusters,Z.shape[1]))
    if clusters>1:centers[1]=centers[0]
    scores=-2*Z@centers.T+(centers*centers).sum(axis=1)
    expected=np.argmin(scores,axis=1)
    actual=native.assign(D,P,projection,centers,raw=True)
    assert np.array_equal(actual,expected),clusters
# Profile counts include missing contexts and duplicate quantile boundaries.
keys=np.arange(9,dtype=np.int64);rows=rng.choice(keys,500)
values=np.column_stack([rng.integers(0,4,500),rng.normal(size=500)]).astype(float);values[::7,0]=np.nan
D,P=native.profiles(keys,rows,values);parts=[]
for v in values.T:
    edges=np.unique(np.quantile(v[np.isfinite(v)],np.arange(1,8)/8))
    code=np.searchsorted(edges,v);code[~np.isfinite(v)]=len(edges)+1
    parts.append(np.bincount(rows*(len(edges)+2)+code,minlength=len(keys)*(len(edges)+2)).reshape(len(keys),-1))
assert np.array_equal(D,np.bincount(rows,minlength=len(keys)))
assert np.array_equal(P,np.column_stack(parts))
print('Cross-language advanced tests passed')
