"""Finite-predicate synthetic indexed pilot. Query-specific joint truth is never
computed by the adaptive evaluator unless all blocks are actually selected.
Exact baseline accesses the SAME predicate-count indexes. Warm-array timing.
"""
import os
for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import numpy as np,time,json,statistics
R=Path(__file__).resolve().parent

def summaries(a,K):
 m,h,n=a.shape;parts=np.array_split(np.arange(n),K);starts=np.array([p[0] for p in parts]);sizes=np.array([len(p) for p in parts]);lab=np.repeat(np.arange(K),sizes)
 p=np.add.reduceat(a.astype(float),starts,axis=2)/sizes
 s=np.maximum.reduceat(a,starts,axis=2).astype(float)
 d=np.add.reduceat(abs(a-p[:,:,lab]),starts,axis=2)/(2*sizes)
 return p,s,d,parts,sizes

def blockstats(sel,p,s,d,sizes):
 m=len(sel);ix=np.arange(m);p=p[ix,sel];s=s[ix,sel];d=d[ix,sel];K=len(sizes)
 M=np.ones((1<<m,K));H=np.zeros_like(M)
 for S in range(1,1<<m):
  i=(S&-S).bit_length()-1;M[S]=M[S^(1<<i)]*s[i]
  if S&(S-1):H[S]=np.minimum.reduce([d[j]*M[S^(1<<j)]+p[j]*H[S^(1<<j)] for j in range(m) if S>>j&1])
 return sizes*np.prod(p,axis=0),sizes*H[-1]

def exact(a,sel):return float(np.prod(a[np.arange(len(sel)),sel].astype(float),axis=0).sum())
def adaptive(a,sel,p,s,d,parts,sizes,eps):
 z,c=blockstats(sel,p,s,d,sizes);lo=np.maximum(0,z-c);hi=z+c;L=float(lo.sum());U=float(hi.sum());pred=float(z.sum());visited=0
 order=np.argsort(-c/sizes,kind='stable')
 for b in order:
  if L>0 and (1-eps)*U<=pred<=(1+eps)*L:break
  if L==U==0:return 0.,0.,0.,visited
  if c[b]==0:continue
  ids=parts[b];truth=float(np.prod(a[np.arange(len(sel))[:,None],np.asarray(sel)[:,None],ids].astype(float),axis=0).sum())
  pred+=truth-z[b];L+=truth-lo[b];U+=truth-hi[b];visited+=len(ids)
 return pred,max(0.,L),max(0.,U),visited

out={'description':__doc__,'configs':[]}
for n in [2048,16384,131072]:
 for family in ['smooth','mixed','heterogeneous','rare_overlap']:
  for seed in [17,29,43]:
   rng=np.random.default_rng(seed);t=time.perf_counter();m=3;levels=8
   # Finite supported predicates: prefix categories 1..8, independently chosen per atom.
   if family in ['smooth','mixed']:
    base=np.repeat(rng.integers(1,5,size=(m,levels,32)),int(np.ceil(n/32)),axis=2)[:,:,:n]
    events=base+rng.binomial(1,.1,size=base.shape)
    if family=='mixed':
     width=n//8;events[:,:,-width:]=rng.poisson(rng.lognormal(0,1.5,size=(m,1,width)),size=(m,levels,width))
   elif family=='heterogeneous':events=rng.poisson(rng.lognormal(0,1.5,size=(m,1,n)),size=(m,levels,n))
   else:
    events=rng.poisson(2,size=(m,levels,n));mask=np.zeros((m,n),bool)
    # Mostly disjoint supports with 1% common keys; zeros are retained.
    assign=rng.integers(0,m,size=n)
    for i in range(m):mask[i]=(assign==i)|(rng.random(n)<.01)
    events*=mask[:,None,:]
   a=np.cumsum(events,axis=1).astype(np.uint32);index_seconds=time.perf_counter()-t
   queries=rng.integers(0,levels,size=(20,m)); index_bytes=a.nbytes
   for K in [32,128]:
    t=time.perf_counter();p,s,d,parts,sizes=summaries(a,K);build=time.perf_counter()-t
    rr=[]
    for qi,sel in enumerate(queries):
     truth=exact(a,sel);et=[]
     for rep in range(5):t=time.perf_counter();v=exact(a,sel);et.append(time.perf_counter()-t)
     for eps in [.1,.5]:
      ts=[]
      for rep in range(5):
       t=time.perf_counter();v,L,U,visited=adaptive(a,sel,p,s,d,parts,sizes,eps);ts.append(time.perf_counter()-t)
      tol=1e-6*max(1,truth,U)
      assert L<=truth+tol and truth<=U+tol
      certified=(truth==0 and L==U==0) or (L>0 and (1-eps)*U<=v+tol and v<=(1+eps)*L+tol)
      assert certified,(family,n,qi,L,U)
      assert truth==0 or abs(v-truth)<=eps*truth+tol
      rr.append(dict(query=qi,selection=sel.tolist(),epsilon=eps,truth=truth,estimate=v,lower=L,upper=U,visited_fraction=visited/n,seconds=statistics.median(ts),exact_seconds=statistics.median(et),speedup=statistics.median(et)/statistics.median(ts)))
    out['configs'].append(dict(n=n,K=K,family=family,seed=seed,index_seconds=index_seconds,summary_seconds=build,index_bytes=index_bytes,summary_bytes=p.nbytes+s.nbytes+d.nbytes,rows=rr))
    (R/'indexed.json').write_text(json.dumps(out,indent=2))
   print(n,family,seed,flush=True)
