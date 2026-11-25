"""Data-only partition search. No query truths or predicates enter partition fitting.
The selected set is empty unless every required accuracy/storage gate passes.
Run with /tmp/ce_compare_env/bin/python partition_search/search.py [dataset ...].
"""
import os
for k in ['OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
import sys,json,time
from pathlib import Path
import numpy as np,pandas as pd
from sklearn.cluster import BisectingKMeans
R=Path(__file__).resolve().parent;ROOT=R.parent
sys.path.insert(0,str(ROOT/'multidataset_study'));import run as engine
sys.path.insert(0,str(ROOT/'reusable_ce'));import experiment as ex

METHODS=['heavy_frequency','mass_balanced','degree_bisect','log_degree_bisect','profile_bisect']
KS=[32,64,128];BUDGETS=[2048,4096,8192];SEEDS=[17,29,43]

def load(name):
 raw=json.loads((ROOT/'multidataset_study'/f'{name}_results.json').read_text())
 folder=ROOT/'multidataset_study/baseline_data'/name
 m=json.loads((folder/'manifest.json').read_text())
 tables={t:pd.read_csv(folder/f'{t}.csv') for t in raw['table_rows']}
 if name=='imdb_1pct':domains={'movie':[('title','id')]+[(t,'movie_id') for t in tables if t!='title']}
 else:domains={'order':[('orders','o_orderkey'),('lineitem','l_orderkey')],'customer':[('customer','c_custkey'),('orders','o_custkey')],'supplier':[('supplier','s_suppkey'),('partsupp','ps_suppkey')],'nation':[('nation','n_nationkey'),('customer','c_nationkey')]}
 return tables,domains,m['queries'],raw

def features(tables,domains):
 result={};allkeys=set(x for cols in domains.values() for x in cols)
 for dom,cols in domains.items():
  keys=np.unique(np.concatenate([tables[t][c].dropna().to_numpy() for t,c in cols]));degree=[];profiles=[]
  for t,c in cols:
   df=tables[t];ix=np.searchsorted(keys,df[c].to_numpy());cnt=np.bincount(ix,minlength=len(keys)).astype(float);degree.append(cnt)
   for attr in df:
    if (t,attr) in allkeys:continue
    v=df[attr].to_numpy();finite=np.isfinite(v);uniq=np.unique(v[finite])
    if len(uniq)<=16:code=np.searchsorted(uniq,v);n=len(uniq)
    else:
     edges=np.unique(np.quantile(v[finite],np.linspace(0,1,9)[1:-1]));code=np.searchsorted(edges,v,side='right');n=len(edges)+1
    code=np.where(finite,code,n);n+=1
    hist=np.bincount(ix*n+code,minlength=len(keys)*n).reshape(len(keys),n)
    profiles.extend(hist.T)
  result[dom]=(keys,np.array(degree).T,np.array(profiles).T)
 return result

def labels_for(keys,D,P,K,method):
 K=min(K,len(keys));order=np.argsort(-D.sum(axis=1),kind='stable');lab=np.empty(len(keys),np.int32)
 head=min(K//4,len(keys));lab[order[:head]]=np.arange(head);tail=order[head:];bins=K-head
 if not len(tail):return lab
 if method=='heavy_frequency':
  for j,g in enumerate(np.array_split(tail,bins)):lab[g]=head+j
 elif method=='mass_balanced':
  mass=D[tail].sum(axis=1);mid=np.cumsum(mass)-mass/2;lab[tail]=head+np.minimum(bins-1,(mid/mass.sum()*bins).astype(int))
 else:
  F=D if method!='profile_bisect' else np.column_stack([D,P])
  if method!='degree_bisect':F=np.log1p(F)
  F=F/np.maximum(np.sqrt(np.mean(F*F,axis=0)),1e-12)
  # Compress identical feature vectors before clustering; counts retain key weights.
  unique,inverse,counts=np.unique(F[tail],axis=0,return_inverse=True,return_counts=True)
  if len(unique)<=bins:cluster=np.arange(len(unique))
  else:cluster=BisectingKMeans(n_clusters=bins,random_state=0,n_init=2,max_iter=100).fit(unique,sample_weight=counts).labels_
  lab[tail]=head+cluster[inverse]
 return np.unique(lab,return_inverse=True)[1].astype(np.int32)

def augment(tables,domains,feat,K,method):
 aug={t:df.copy() for t,df in tables.items()};sizes={};maps={}
 for dom,cols in domains.items():
  keys,D,P=feat[dom];lab=labels_for(keys,D,P,K,method);sz=np.bincount(lab);sizes[dom]=sz
  maps[dom]=dict(keys=keys,labels=lab,sizes=sz)
  for t,c in cols:
   idx=np.searchsorted(keys,aug[t][c].to_numpy());aug[t]['__b_'+c]=lab[idx];aug[t]['__n_'+c]=sz[lab[idx]]
 return aug,sizes,maps

def compile_queries(queries,domains):
 lookup={x:d for d,cols in domains.items() for x in cols};out=[]
 for q in queries:
  _,tables,keys,local,joins,groups=engine.bm.parse(q['encoded_sql']);factors=[]
  for a,t in tables.items():
   kk=sorted(keys[a]);axes=[next(i for i,g in enumerate(groups) if (a,k) in g) for k in kk]
   preds=[(e.this.name,ex.OPS[type(e)],ex.literal(e.expression)) for e in local[a]]
   factors.append((t,kk,axes,preds))
  out.append((factors,[lookup[(tables[g[0][0]],g[0][1])] for g in groups],[len(set(a for a,k in g)) for g in groups]))
 return out

def predict(c,syn,sizes):
 factors,doms,degrees=c;shape=tuple(len(sizes[d]) for d in doms);joint=np.ones(shape)
 for t,keys,axes,preds in factors:
  df=syn[t];mask=np.ones(len(df['__w']),bool)
  for col,op,value in preds:mask &= op(df[col],value)
  dims=tuple(shape[a] for a in axes)
  codes=np.zeros(int(mask.sum()),np.int64)
  for k,n in zip(keys,dims):codes=codes*n+df['__b_'+k][mask]
  f=np.bincount(codes,weights=df['__w'][mask],minlength=int(np.prod(dims))).reshape(dims)
  if axes==[1,0]:f=f.T
  target=[1]*len(shape)
  for a in axes:target[a]=shape[a]
  joint*=f.reshape(target)
 for a,(d,degree) in enumerate(zip(doms,degrees)):
  target=[1]*len(shape);target[a]=shape[a];joint*=np.asarray(sizes[d],float).reshape(target)**(1-degree)
 return float(joint.sum())

def metric(rows):
 q=[max(max(x['estimate'],1)/x['truth'],x['truth']/max(x['estimate'],1)) for x in rows if x['truth']>0]
 return dict(median=float(np.median(q)),p95=float(np.quantile(q,.95)),max=float(max(q)),false_zeros=sum(x['truth']>0 and x['estimate']==0 for x in rows),false_positives=sum(x['truth']==0 and x['estimate']>0 for x in rows))

def payload(syn,maps):
 # Same fixed-width accounting for reference/candidates. No savings credited
 # simply for dropping columns or using a different scalar representation.
 sample=sum(df.memory_usage(index=False,deep=True).sum() for df in syn.values())
 mapbytes=sum(v['keys'].nbytes+v['labels'].nbytes+v['sizes'].nbytes for v in maps.values())
 return dict(sample_bytes=int(sample),map_bytes=int(mapbytes),total_bytes=int(sample+mapbytes),sample_rows=sum(len(df) for df in syn.values()))

def run(name):
 tables,domains,queries,raw=load(name);compiled=compile_queries(queries,domains);start=time.perf_counter();feat=features(tables,domains)
 out=dict(dataset=name,feature_seconds=time.perf_counter()-start,configs=[],reference=[],protocol=dict(methods=METHODS,K=KS,budgets=BUDGETS,seeds=SEEDS,selection='strict median AND p95 below every available baseline, all seeds; storage below original256/8192',fitting='data only, no SQL predicates or cardinality labels',validation='exploratory existing workloads, not held out'))
 for seed in SEEDS:
  aug,sz,maps=augment(tables,domains,feat,256,'heavy_frequency');syn,_=engine.samples(aug,8192,'stratified',seed)
  arrays={t:{c:df[c].to_numpy() for c in df} for t,df in syn.items()}
  rows=[dict(query=q['query'],truth=q['truth'],estimate=predict(c,arrays,sz)) for q,c in zip(queries,compiled)]
  old=next(c for c in raw['configs'] if c['K']==256 and c['budget']==8192 and c['kind']=='stratified' and c['seed']==seed)
  assert all(np.isclose(r['estimate'],o['estimate'],rtol=1e-8,atol=1e-6) for r,o in zip(rows,old['rows']))
  out['reference'].append(dict(seed=seed,metric=metric(rows),payload=payload(syn,maps)))
 for method in METHODS:
  for K in KS:
   start=time.perf_counter();aug,sz,maps=augment(tables,domains,feat,K,method);build=time.perf_counter()-start
   np.savez_compressed(R/f'{name}_{method}_{K}_maps.npz',**{d+'_'+k:v[k] for d,v in maps.items() for k in v})
   for budget in [None]+BUDGETS:
    for seed in ([17] if budget is None else SEEDS):
     syn,_=engine.samples(aug,budget,'full' if budget is None else 'stratified',seed)
     arrays={t:{c:df[c].to_numpy() for c in df} for t,df in syn.items()};t0=time.perf_counter()
     rows=[dict(query=q['query'],truth=q['truth'],estimate=predict(c,arrays,sz)) for q,c in zip(queries,compiled)]
     elapsed=time.perf_counter()-t0
     # Independent SQL check for first, middle, last query per partition (full data).
     if budget is None:
      db=engine.connect()
      for t,df in syn.items():db.register('sample_'+t,df)
      for i in [0,len(queries)//2,len(queries)-1]:
       check=db.execute(engine.grouped(queries[i]['encoded_sql'],'block','sample_')).fetchall()[0][0]
       assert np.isclose(rows[i]['estimate'],check,rtol=1e-9,atol=1e-6),(name,method,K,i,check,rows[i])
      db.close()
     out['configs'].append(dict(method=method,K=K,budget=budget,seed=seed,actual_bins={d:len(s) for d,s in sz.items()},build_seconds=build,evaluation_seconds=elapsed,metric=metric(rows),payload=payload(syn,maps),rows=rows))
   (R/f'{name}_results.json').write_text(json.dumps(out,indent=2))
   vals=[c['metric']['median'] for c in out['configs'][-3:]];print(name,method,K,'8192 medians',vals,flush=True)
 print('DONE',name,flush=True)
if __name__=='__main__':
 for name in sys.argv[1:] or ['tpch_0.1','tpch_0.01','imdb_1pct']:run(name)
