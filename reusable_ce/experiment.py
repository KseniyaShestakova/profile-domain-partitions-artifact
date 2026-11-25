"""Reusable table samples; no database calls or result caching during estimation."""
import sys,time,json,statistics
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'real_ce_benchmark'))
import benchmark as bm
from sqlglot import exp
OUT=Path(__file__).resolve().parent
K=256; HEAD=64

def prepare():
 db,load=bm.load(); start=time.perf_counter(); sizes={}; mappings={}
 for domain,cols in [('u',bm.USER),('p',bm.POST)]:
  union=' UNION ALL '.join(f'SELECT {a} AS key FROM {t} WHERE {a} IS NOT NULL' for t,aa in cols.items() for a in aa)
  df=db.execute('SELECT key,count(*) frequency FROM ('+union+') GROUP BY key ORDER BY key').df()
  order=np.argsort(-df.frequency.to_numpy(),kind='stable'); labels=np.empty(len(df),np.int32)
  labels[order[:HEAD]]=np.arange(HEAD); tail=order[HEAD:]
  labels[tail]=HEAD+np.minimum(K-HEAD-1,np.arange(len(tail))*(K-HEAD)//len(tail))
  sizes[domain]=np.bincount(labels,minlength=K).astype(float)
  mappings[domain]=pd.Series(labels,index=df.key)
 tables={}
 for table, in db.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='main'").fetchall():
  df=db.execute(f'SELECT * FROM {table}').df(); arrays={}
  for col in df:
   s=df[col]
   arrays[col]=s.to_numpy(dtype='datetime64[us]') if pd.api.types.is_datetime64_any_dtype(s.dtype) else s.to_numpy(dtype=float,na_value=np.nan)
   dom=bm.DOM.get((table.lower(),col.lower()))
   if dom: arrays['__b_'+col]=s.map(mappings[dom]).fillna(-1).to_numpy(dtype=np.int32)
  tables[table]=arrays
 db.close()
 return tables,sizes,dict(load_seconds=load,build_seconds=time.perf_counter()-start)

def sample(tables,budget,kind,seed):
 start=time.perf_counter(); rng=np.random.default_rng(seed); out={}; counts={}
 for table,a in tables.items():
  n=len(a['Id'])
  if budget is None or n<=budget: idx=np.arange(n); w=np.ones(n)
  elif kind=='uniform':
   idx=rng.choice(n,budget,replace=False); w=np.full(budget,n/budget)
  else:
   # Fixed schema-based strata: user bucket where present, otherwise post bucket.
   keys=[key for key in a if key.startswith('__b_')]
   key=next((key for key in keys if bm.DOM[(table.lower(),key[4:].lower())]=='u'),keys[0])
   b=a[key]
   if kind=='stratified_types':
    # Fixed schema categories, independent of query thresholds and truth labels.
    typecol=next((c for c in ['PostHistoryTypeId','VoteTypeId','PostTypeId','LinkTypeId'] if c in a),None)
    if typecol:
     _,category=np.unique(a[typecol],return_inverse=True)
     b=(b.astype(np.int64)+1)*(int(category.max())+1)+category
   strata=np.unique(b); floor=min(32,budget//len(strata))
   idxs=[]; weights=[]
   for value in strata:
    ids=np.flatnonzero(b==value); take=min(len(ids),max(1,floor+int((budget-floor*len(strata))*len(ids)/n)))
    idxs.append(rng.choice(ids,take,replace=False)); weights.append(np.full(take,len(ids)/take))
   idx=np.concatenate(idxs); w=np.concatenate(weights)
  out[table]={k:np.ascontiguousarray(v[idx]) for k,v in a.items()};out[table]['__w']=w
  counts[table]=dict(population=n,sample=len(idx))
 return out,dict(seconds=time.perf_counter()-start,counts=counts,bytes=sum(v.nbytes for a in out.values() for v in a.values()))

def literal(e):
 if isinstance(e,exp.Cast): return np.datetime64(e.this.this,'us')
 if isinstance(e,exp.Neg): return -literal(e.this)
 if isinstance(e,exp.Literal): return e.this if e.is_string else float(e.this)
 raise ValueError(e)

OPS={exp.EQ:np.equal,exp.GT:np.greater,exp.GTE:np.greater_equal,exp.LT:np.less,exp.LTE:np.less_equal,exp.NEQ:np.not_equal}
def compile_query(sql):
 _,tables,keys,local,joins,groups=bm.parse(sql); factors=[]
 for alias,table in tables.items():
  kk=sorted(keys[alias]); axes=[next(i for i,g in enumerate(groups) if (alias,k) in g) for k in kk]
  assert len(axes)==len(set(axes))
  preds=[]
  for e in local[alias]:
   assert isinstance(e.this,exp.Column),e
   preds.append((e.this.name,OPS[type(e)],literal(e.expression)))
  factors.append((table,kk,axes,preds))
 domains=[bm.DOM[(tables[g[0][0]].lower(),g[0][1].lower())] for g in groups]
 degrees=[len({a for a,k in g}) for g in groups]
 assert len(groups)<=2
 return factors,domains,degrees

def predict(compiled,syn,sizes):
 factors,domains,degrees=compiled; joint=np.ones((K,)*len(domains)); hits=[]
 for table,keys,axes,preds in factors:
  a=syn[table]; mask=np.ones(len(a['__w']),dtype=bool)
  for col,op,value in preds: mask &= op(a[col],value)
  for key in keys:mask &= a['__b_'+key]>=0
  hits.append(int(mask.sum()))
  codes=np.zeros(hits[-1],dtype=np.int64)
  for key in keys:codes=codes*K+a['__b_'+key][mask]
  f=np.bincount(codes,weights=a['__w'][mask],minlength=K**len(keys)).reshape((K,)*len(keys))
  if len(axes)==2 and axes==[1,0]:f=f.T
  shape=[1]*len(domains)
  for axis in axes:shape[axis]=K
  joint*=f.reshape(shape)
 for axis,(dom,degree) in enumerate(zip(domains,degrees)):
  shape=[1]*len(domains);shape[axis]=K
  joint*=np.power(sizes[dom],1-degree).reshape(shape)
 return float(joint.sum()),min(hits)

def run():
 tables,sizes,prep=prepare(); ref=json.loads((bm.ROOT/'results.json').read_text())['rows']; compiled=[compile_query(r['sql']) for r in ref]
 ab=json.loads((bm.ROOT/'ablation_results.json').read_text())[-1]['rows']; result=dict(preparation=prep,K=K,head=HEAD,configs=[])
 for budget,kind,seeds in [(None,'full',[17]),(8192,'uniform',[17,29,43]),(8192,'stratified',[17,29,43]),(32768,'uniform',[17,29,43]),(32768,'stratified',[17,29,43]),(8192,'stratified_types',[17,29,43])]:
  for seed in seeds:
   syn,meta=sample(tables,budget,kind,seed); rows=[]
   for i,(r,c) in enumerate(zip(ref,compiled)):
    pred,hits=predict(c,syn,sizes); ts=[]
    for rep in range(7):
     start=time.perf_counter(); p,h=predict(c,syn,sizes); ts.append(time.perf_counter()-start)
    if budget is None:assert np.isclose(pred,ab[i]['estimate'],rtol=1e-9,atol=1e-6),(i,pred,ab[i]['estimate'])
    rows.append(dict(query=i,truth=r['truth'],estimate=pred,min_sample_hits=hits,seconds=statistics.median(ts),qerror=max(max(1,pred)/r['truth'],r['truth']/max(1,pred))))
   config=dict(budget=budget,kind=kind,seed=seed,meta=meta,rows=rows); result['configs'].append(config)
   (OUT/'results.json').write_text(json.dumps(result,indent=2))
   print(budget,kind,seed,'Q',np.quantile([r['qerror'] for r in rows],[.5,.95,1]),'ms',1000*np.median([r['seconds'] for r in rows]),'MB',meta['bytes']/1e6,'zeros',sum(r['estimate']==0 for r in rows),flush=True)
if __name__=='__main__':run()
