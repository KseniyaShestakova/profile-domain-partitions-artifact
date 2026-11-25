"""Available-workspace rerun: fixed degree partitions, 89 positive-count stars.
50% means |estimate-truth|/truth <= 0.5, not multiplicative factor two.
Archived estimators are not rerun; their predictions are signature-verified.
"""
import os
for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import sys,json,time,hashlib
import numpy as np
R=Path(__file__).resolve().parent;root=R.parent
sys.path[:0]=[str(root/'benchmark_deps'),str(root/'reusable_ce')]
import experiment as e
e.K=64;e.HEAD=16
start=time.perf_counter();T,_,prep=e.prepare()
ref=json.loads((root/'real_ce_benchmark/results.json').read_text())['rows']
index,archived,_=e.bm.archived()
domains={}
for dom,cols in [('u',e.bm.USER),('p',e.bm.POST)]:
    vals=np.concatenate([T[t][c][np.isfinite(T[t][c])] for t,cc in cols.items() for c in cc])
    keys,freq=np.unique(vals,return_counts=True);domains[dom]=dict(keys=keys,freq=freq)
queries=[]
for qi,r in enumerate(ref):
    fs,ds,_=e.compile_query(r['sql'])
    if len(ds)!=1:continue
    keys=domains[ds[0]]['keys'];A=[];tt=time.perf_counter()
    for table,kk,axes,preds in fs:
        a=T[table];mask=np.isfinite(a[kk[0]])
        for col,op,v in preds:mask &= op(a[col],v)
        x,c=np.unique(a[kk[0]][mask],return_counts=True);v=np.zeros(len(keys));v[np.searchsorted(keys,x)]=c;A.append(v)
    A=np.array(A);count_seconds=time.perf_counter()-tt
    truth=float(np.prod(A,axis=0).sum());assert truth==r['truth'] and truth>0
    pos=index.get(e.bm.normal(r['sql']))
    archived_est={name:float(pred[pos]) for name,pred in archived.items() if pos is not None and pos<len(pred)}
    assert archived_est==r['archived_estimates']
    queries.append(dict(id=qi,domain=ds[0],A=A,truth=truth,sql=r['sql'],archived=archived_est,factor_seconds=count_seconds))
assert len(queries)==89
print('factors ready',time.perf_counter()-start,flush=True)
db,load=e.bm.load();native={}
for q in queries:
    tt=time.perf_counter();plan=json.loads(db.execute('EXPLAIN (FORMAT JSON) '+q['sql']).fetchone()[1]);p=e.bm.estimate_node(plan[0]);elapsed=time.perf_counter()-tt
    native[q['id']]=dict(estimate=p,explain_seconds=elapsed)
db.close()

def groups(d,K,head):
    order=np.argsort(-d['freq'],kind='stable')
    return [np.array([i]) for i in order[:head]]+[a for a in np.array_split(order[head:],K-head) if len(a)]

def stats(A,parts):
    order=np.concatenate(parts);sizes=np.array([len(a) for a in parts]);starts=np.r_[0,np.cumsum(sizes)[:-1]];lab=np.repeat(np.arange(len(parts)),sizes)
    a=A[:,order];m=len(a);p=np.add.reduceat(a,starts,axis=1)/sizes;s=np.maximum.reduceat(a,starts,axis=1);d=np.add.reduceat(abs(a-p[:,lab]),starts,axis=1)/(2*sizes)
    pm=np.ones((1<<m,len(parts)));dp=np.zeros_like(pm)
    for st in range(1,1<<m):
        i=(st&-st).bit_length()-1;pm[st]=pm[st^(1<<i)]*s[i]
        if st&(st-1):dp[st]=np.minimum.reduce([d[i]*pm[st^(1<<i)]+p[i]*dp[st^(1<<i)] for i in range(m) if st>>i&1])
    z=sizes*np.prod(p,axis=0);c=sizes*dp[-1]
    mfv=sizes*np.minimum.reduce([p[i]*pm[((1<<m)-1)^(1<<i)] for i in range(m)])
    truth=np.add.reduceat(np.prod(a,axis=0),starts);entries=np.add.reduceat(np.count_nonzero(a,axis=0),starts)
    return z,c,truth,entries,mfv

checks=0
def validate(L,U,t):
    global checks
    checks+=int(np.size(t));tol=1e-7*np.maximum(1,np.maximum(abs(U),abs(t)))
    assert np.all(L<=t+tol) and np.all(U>=t-tol)

def certify(p,L,U,eps):
    # Exclude the vacuous zero estimate at 100%, and require positive L.
    return bool(p is not None and p>0 and L>0 and max(abs(p-L)/L,abs(p-U)/U)<=eps+1e-12)

def replay(z,c,t,w,eps,clipped):
    unresolved=np.ones(len(z),bool);exact=0.;cost=0;steps=0
    order=np.flatnonzero(c>1e-12);order=order[np.argsort(-c[order]/np.maximum(w[order],1),kind='stable')]
    for step in range(len(order)+1):
        h=float(exact+z[unresolved].sum());cc=float(c[unresolved].sum())
        L=float(exact+np.maximum(0,z[unresolved]-c[unresolved]).sum()) if clipped else max(0,h-cc)
        U=h+cc;validate(L,U,float(t.sum()))
        if certify(h,L,U,eps):break
        if step==len(order):raise AssertionError('Exact refinement did not certify')
        b=order[step];unresolved[b]=False;exact+=t[b];cost+=int(w[b]);steps+=1
    return dict(blocks=steps,entries=cost,fraction=cost/max(1,int(w.sum())),estimate=h,lower=L,upper=U)

out=dict(description=__doc__,scope='89 stars only; fixed partitions; FactorJoin evaluated separately by run_factorjoin.py',preparation=prep,factor_preparation_seconds=sum(q['factor_seconds'] for q in queries),native_load_seconds=load,engine=e.bm.duckdb.__version__,configs=[])
for K in [64,128,256]:
 for head in sorted({16,K//4}):
    rows=[];parts={dom:groups(d,K,head) for dom,d in domains.items()}
    for q in queries:
        tt=time.perf_counter();z,c,t,w,mfv=stats(q['A'],parts[q['domain']]);seconds=time.perf_counter()-tt
        validate(np.maximum(0,z-c),z+c,t);validate(0,mfv,t)
        h=float(z.sum());C=float(c.sum());L=float(np.maximum(0,z-c).sum());U=h+C;oldL=max(0,h-C)
        estimates={'block':h,'mfv_formula_only':float(mfv.sum()),'duckdb_fresh':native[q['id']]['estimate'],**q['archived']}
        metrics={}
        for method,p in estimates.items():
            metrics[method]=dict(estimate=p,empirical_50pct=bool(p is not None and p>=0 and abs(p-q['truth'])<=.5*q['truth']+1e-9),empirical_factor_two=bool(p is not None and p>0 and q['truth']/2<=p<=2*q['truth']),zero=bool(p==0),certified_10pct=certify(p,L,U,.1),certified_50pct=certify(p,L,U,.5),certified_factor_two=bool(p is not None and p>0 and L>0 and U/2<=p<=2*L))
        rr=dict(query=q['id'],truth=q['truth'],domain=q['domain'],estimate=h,certificate=C,lower=L,upper=U,old_lower=oldL,total_entries=int(w.sum()),stats_seconds=seconds,metrics=metrics,replay={})
        for clipped in [False,True]:
            for eps in [.1,.5,1.]:rr['replay'][f'{"clipped" if clipped else "global"}_{eps}']=replay(z,c,t,w,eps,clipped)
        rows.append(rr)
    out['configs'].append(dict(K=K,head=head,rows=rows));out['checked_intervals']=checks
    (R/'results.json').write_text(json.dumps(out,indent=2));print(K,head,'done',checks,flush=True)
(R/'native_results.json').write_text(json.dumps(native,indent=2))
print('done',flush=True)
