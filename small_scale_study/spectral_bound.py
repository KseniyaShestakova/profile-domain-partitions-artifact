from pathlib import Path
import numpy as np,json,time,itertools
R=Path(__file__).resolve().parent
rng=np.random.default_rng(20261015)
probe_rng=np.random.default_rng(20261016);probe_delta=.01/8100
def trprod(arr):
 v=arr[0]
 for a in arr[1:]:v=v@a
 return float(np.trace(v))
def bound(mats,groups):
 K=len(groups);ss=[];inflation=[];norm_failures=0
 for A in mats:
  RP=np.zeros((K,K));LP=np.zeros((2*K,2*K));M=np.zeros((K,K));L=np.zeros((2*K,2*K));P=np.zeros((K,K));F=np.zeros((K,K));d=np.zeros((K,K));one=np.zeros((K,K));support=np.zeros((K,K))
  for i,ia in enumerate(groups):
   for j,ib in enumerate(groups):
    B=A[np.ix_(ia,ib)];n,m=B.shape;mu=B.mean();a=mu*np.sqrt(n*m);r=(B.sum(axis=0)-n*mu)/np.sqrt(n);c=(B.sum(axis=1)-m*mu)/np.sqrt(m);T=B-B.mean(axis=0)[None,:]-B.mean(axis=1)[:,None]+mu
    rho=np.linalg.norm(T,2);f=np.linalg.norm(T,'fro');G=probe_rng.normal(size=(n,4));Y=G
    for power in range(4):Y=T@(T.T@Y)
    rhoP=min(f,(np.sqrt(2/np.pi)*probe_delta**(-1/4)*max(np.linalg.norm(Y,axis=0)))**(1/8))
    norm_failures+=int(rhoP+1e-10<rho)
    if rho>1e-10:inflation.append(rhoP/rho)
    RP[i,j]=rhoP;LP[2*i:2*i+2,2*j:2*j+2]=[[a,np.linalg.norm(r)],[np.linalg.norm(c),rhoP]]
    M[i,j]=a;P[i,j]=rho;F[i,j]=f;L[2*i:2*i+2,2*j:2*j+2]=[[a,np.linalg.norm(r)],[np.linalg.norm(c),rho]];d[i,j]=.5*np.mean(abs(B-mu));one[i,j]=.5*np.mean(abs(B.mean(axis=0)-mu));support[i,j]=B.max()
  ss.append((M,L,P,F,d,one,support,RP,LP))
 z=trprod([s[0] for s in ss]);mixed=max(0.,trprod([s[1] for s in ss])-z-trprod([s[2] for s in ss]));core=min(trprod([s[3] if i in pair else s[2] for i,s in enumerate(ss)]) for pair in itertools.combinations(range(len(mats)),2))
 cb=0.;ell=len(mats)
 for classes in itertools.product(range(K),repeat=ell):
  N=np.prod([len(groups[k]) for k in classes]);mu=[];ds=[];mx=[]
  for i,s in enumerate(ss):
   a,b=classes[i],classes[(i+1)%ell];mu.append(s[0][a,b]/np.sqrt(len(groups[a])*len(groups[b])));ds.append(s[4 if i==0 else 5][a,b]);mx.append(s[6][a,b])
  cb+=N*sum(ds[i]*np.prod(mu[:i])*np.prod(mx[i+1:]) for i in range(ell-1))
 mixedP=max(0.,trprod([s[8] for s in ss])-z-trprod([s[7] for s in ss]));coreP=min(trprod([s[3] if i in pair else s[7] for i,s in enumerate(ss)]) for pair in itertools.combinations(range(len(mats)),2))
 return z,mixed+core,cb,mixedP+coreP,norm_failures,float(np.median(inflation))
rows=[]
