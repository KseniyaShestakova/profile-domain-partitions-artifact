"""Controlled relational experiment: recover hidden equal-degree communities.

Fixed domain partition shared across all atoms; triangle and 4-cycle full CQs.
Spectral proposals optimize relation fit (not true counts). Final certificates
use the previous paper's cycle/SVD and boundary formulas. Dense small-domain
mechanism study, not a large-domain speed benchmark.
"""
import os
for key in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[key]='1'
from pathlib import Path
import numpy as np,json,time
R=Path(__file__).resolve().parent
source=(R/'spectral_bound.py').read_text()
# Freeze/use the previously audited bound; no previous experimental loops run.
exec(compile(source[:source.index('rows=[]')],__file__,'exec'))

def means(A,groups):
    B=np.zeros_like(A)
    for x in groups:
        for y in groups:B[np.ix_(x,y)]=A[np.ix_(x,y)].mean()
    return B

def energy(mats,groups):
    return sum(float(np.sum((A-means(A,groups))**2)) for A in mats)

def learn(mats):
    n=len(mats[0]);groups=[np.arange(n)];snap={};trace=[];start=time.perf_counter()
    for cap in [2,4]:
        while len(groups)<cap:
            residual=[A-means(A,groups) for A in mats];before=energy(mats,groups)
            best=None;bestenergy=float('inf')
            for j,ids in enumerate(groups):
                if len(ids)<2:continue
                Y=np.concatenate([D[ids] for D in residual]+[D.T[ids] for D in residual],axis=1)
                vals,V=np.linalg.eigh(Y@Y.T)
                dirs=[V[:,-k] for k in range(1,min(2,len(ids))+1)]
                # Include degree-median fallback, so structure-free cases can split.
                dirs.append(sum(A.sum(axis=0)+A.sum(axis=1) for A in mats)[ids])
                seen=set()
                for score in dirs:
                    for th in [0.,float(np.median(score))]:
                        yes=score>th
                        if not yes.any() or yes.all():continue
                        sig=tuple(ids[yes])
                        if sig in seen:continue
                        seen.add(sig);parts=groups[:j]+[ids[~yes],ids[yes]]+groups[j+1:]
                        ee=energy(mats,parts)
                        if ee<bestenergy:bestenergy=ee;best=parts
                # Balanced deterministic fallback also handles constant vectors.
                parts=groups[:j]+[ids[:len(ids)//2],ids[len(ids)//2:]]+groups[j+1:]
                ee=energy(mats,parts)
                if ee<bestenergy:bestenergy=ee;best=parts
            assert bestenergy<=before+1e-7
            groups=best;trace.append(dict(classes=len(groups),energy=bestenergy,gain=before-bestenergy))
        snap[cap]=dict(groups=[g.copy() for g in groups],seconds=time.perf_counter()-start)
    return snap,trace

def matrix(family,n,labels,rng):
    if family=='iid':return (rng.random((n,n))<.5).astype(float)
    if family=='perfect_community':return (labels[:,None]==labels[None,:]).astype(float)
    A=np.zeros((n,n))
    # Independent row/column permutations and cyclic offsets give exact regularity.
    if family=='regular_null':
        rows=rng.permutation(n);cols=rng.permutation(n)
        for off in rng.choice(n,n//2,replace=False):A[rows,cols[(np.arange(n)+off)%n]]=1
    else:
        h=n//2
        for a in [0,1]:
            for b in [0,1]:
                rows=rng.permutation(np.flatnonzero(labels==a));cols=rng.permutation(np.flatnonzero(labels==b))
                degree=3*n//8 if a==b else n//8
                for off in rng.choice(h,degree,replace=False):A[rows,cols[(np.arange(h)+off)%h]]=1
    assert np.all(A.sum(axis=0)==n//2) and np.all(A.sum(axis=1)==n//2)
    return A

rows=[];traces=[];partition_arrays={}
for n in [64,128]:
 for seed in [101,203,307]:
  for family in ['perfect_community','regular_community','regular_null','iid']:
   for ell in [3,4]:
    rng=np.random.default_rng(seed+n*100+ell)
    labels=np.arange(n)%2;rng.shuffle(labels)
    mats=[matrix(family,n,labels,rng) for _ in range(ell)]
    truth=trprod(mats);learned,trace=learn(mats)
    traces.append(dict(n=n,seed=seed,family=family,length=ell,trace=trace))
    degree=sum(A.sum(axis=0)+A.sum(axis=1) for A in mats)
    order=np.argsort(-degree,kind='stable');random_order=rng.permutation(n)
    for K in [2,4]:
     for method in ['degree','random','spectral_fit']:
      groups=learned[K]['groups'] if method=='spectral_fit' else list(np.array_split(order if method=='degree' else random_order,K))
      t=time.perf_counter();z,c,b,*_=bound(mats,groups);elapsed=time.perf_counter()-t;cert=min(c,b)
      assert abs(z-truth)<=cert+1e-7*max(1,truth,z,cert)
      assignment=np.empty(n,np.int32)
      for j,ids in enumerate(groups):assignment[ids]=j
      ident=f'{n}_{seed}_{family}_{ell}_{K}_{method}';partition_arrays[ident]=assignment
      rows.append(dict(n=n,seed=seed,family=family,length=ell,K=K,method=method,truth=truth,estimate=z,certificate=cert,cycle_certificate=c,boundary_certificate=b,relative_error=abs(z-truth)/truth,C_over_estimate=cert/max(z,1),certified_10pct=bool(z>cert and cert<=z/11),fit_energy=energy(mats,groups),learning_seconds=learned[K]['seconds'] if method=='spectral_fit' else None,certificate_seconds=elapsed))
    # A query-certificate guard selects among supplied checkpoints; it does not
    # search all refinements or guarantee a globally best partition.
    z,c,b,*_=bound(mats,[np.arange(n)]);cert=min(c,b)
    one=dict(n=n,seed=seed,family=family,length=ell,K=1,method='one',truth=truth,estimate=z,certificate=cert,cycle_certificate=c,boundary_certificate=b,relative_error=abs(z-truth)/truth,C_over_estimate=cert/max(z,1),certified_10pct=bool(z>cert and cert<=z/11),fit_energy=energy(mats,[np.arange(n)]))
    rows.append(one)
    for K in [2,4]:
     for method in ['degree','spectral_fit']:
      candidates=[one]+[r for r in rows if r['n']==n and r['seed']==seed and r['family']==family and r['length']==ell and r['method']==method and r['K']<=K]
      chosen=min(candidates,key=lambda r:(r['C_over_estimate'],r['K']))
      row=dict(chosen);row.update(K=K,actual_classes=chosen['K'],method=method+'_guarded');rows.append(row)
    print(n,seed,family,ell,flush=True)
    (R/'cycle_results.json').write_text(json.dumps(dict(description=__doc__,rows=rows,traces=traces),indent=2))
    np.savez_compressed(R/'cycle_partitions.npz',**partition_arrays)
