"""Generic SQL block estimator pilot. Reduced IMDb/JOB-light and custom CQs
on TPC-H-generated data; no claim of complete TPC benchmark compliance.
All full-data truths are freshly computed by grouped exact SQL.
"""
import os
for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[k]='1'
from pathlib import Path
import sys,json,time,statistics,argparse,hashlib
import numpy as np,pandas as pd
R=Path(__file__).resolve().parent;sys.path[:0]=[str(R.parent/'benchmark_deps'),str(R.parent/'real_ce_benchmark')]
import benchmark as bm
import duckdb,sqlglot
from sqlglot import exp

def connect():
 db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='2GB'");return db

def workload_tpch():
 queries=[]
 # Parameters declared before observing truth; 5 templates x 12 combinations.
 for i in range(12):
  year=1993+i%5;seg=['AUTOMOBILE','BUILDING','FURNITURE','MACHINERY','HOUSEHOLD'][i%5];q=10+(i%4)*10;reg=i%5
  variants=[
   ('orders_lineitem',f"SELECT COUNT(*) FROM orders o,lineitem l WHERE o.o_orderkey=l.l_orderkey AND o.o_orderdate>=DATE '{year}-01-01' AND l.l_quantity<={q}"),
   ('customer_orders',f"SELECT COUNT(*) FROM customer c,orders o WHERE c.c_custkey=o.o_custkey AND c.c_mktsegment='{seg}' AND o.o_totalprice>{50000+10000*i}"),
   ('customer_orders_lineitem',f"SELECT COUNT(*) FROM customer c,orders o,lineitem l WHERE c.c_custkey=o.o_custkey AND o.o_orderkey=l.l_orderkey AND c.c_mktsegment='{seg}' AND l.l_discount>={.01*(i%7):.2f}"),
   ('supplier_partsupp',f"SELECT COUNT(*) FROM supplier s,partsupp ps WHERE s.s_suppkey=ps.ps_suppkey AND s.s_acctbal>{1000*i} AND ps.ps_availqty>{500*(i%8)}"),
   ('nation_customer_orders',f"SELECT COUNT(*) FROM nation n,customer c,orders o WHERE n.n_nationkey=c.c_nationkey AND c.c_custkey=o.o_custkey AND n.n_regionkey={reg} AND o.o_orderdate>=DATE '{year}-01-01'")]
  queries += [dict(template=t,sql=s) for t,s in variants]
 return list({q['sql']:q for q in queries}.values())

def grouped(sql,mode,prefix):
 _,tables,keys,local,joins,groups=bm.parse(sql);ctes=[]
 for alias,table in tables.items():
  kk=sorted(keys[alias]);selected=[];by=[]
  for key in kk:
   if mode=='block':
    selected += [f'{alias}.__b_{key} AS {key}',f'{alias}.__n_{key} AS __n_{key}'];by += [f'{alias}.__b_{key}',f'{alias}.__n_{key}']
   else:selected.append(f'{alias}.{key}');by.append(f'{alias}.{key}')
  selected.append(('COUNT(*)' if mode=='truth' else f'SUM({alias}.__w)')+' AS __w')
  where=' AND '.join(e.sql(dialect='duckdb') for e in local[alias]) or 'TRUE'
  ctes.append(f'g_{alias} AS (SELECT '+','.join(selected)+f' FROM {prefix}{table} {alias} WHERE '+where+(' GROUP BY '+','.join(by) if by else '')+')')
 terms=[f'CAST({a}.__w AS '+('HUGEINT' if mode=='truth' else 'DOUBLE')+')' for a in tables]
 if mode=='block':
  for g in groups:
   a,k=g[0];terms.append(f'POWER({a}.__n_{k},{1-len({aa for aa,kk in g})})')
 wh=' AND '.join(e.sql(dialect='duckdb') for e in joins) or 'TRUE'
 return 'WITH '+','.join(ctes)+' SELECT COALESCE(SUM('+ '*'.join(terms)+'),0) FROM '+','.join(f'g_{a} {a}' for a in tables)+' WHERE '+wh

def make_partitions(tables,domains,K):
 out={t:df.copy() for t,df in tables.items()};meta={}
 for domain,columns in domains.items():
  vals=np.concatenate([tables[t][c].dropna().to_numpy() for t,c in columns]);keys,freq=np.unique(vals,return_counts=True);order=np.argsort(-freq,kind='stable');head=min(K//4,len(keys));parts=[np.array([i]) for i in order[:head]]+[g for g in np.array_split(order[head:],max(1,K-head)) if len(g)]
  labels=np.empty(len(keys),int);sz=np.empty(len(keys),int)
  for b,ids in enumerate(parts):labels[ids]=b;sz[ids]=len(ids)
  lm=pd.Series(labels,index=keys);nm=pd.Series(sz,index=keys)
  for t,c in columns:out[t]['__b_'+c]=out[t][c].map(lm);out[t]['__n_'+c]=out[t][c].map(nm)
  meta[domain]=dict(domain_size=len(keys),classes=len(parts))
 return out,meta

def samples(tables,budget,kind,seed):
 rng=np.random.default_rng(seed);out={};meta={}
 for t,df in tables.items():
  n=len(df)
  if budget is None or n<=budget:sample=df.copy();sample['__w']=1.
  elif kind=='uniform':
   ids=rng.choice(n,budget,replace=False);sample=df.iloc[ids].copy();sample['__w']=n/budget
  else:
   key=next(c for c in df if c.startswith('__b_'));groups=df.groupby(key,dropna=False,sort=True).indices;g=len(groups);base=min(8,budget//g);chunks=[]
   for ids in groups.values():
    take=min(len(ids),max(1,base+int((budget-base*g)*len(ids)/n)));pick=rng.choice(ids,take,replace=False);x=df.iloc[pick].copy();x['__w']=len(ids)/take;chunks.append(x)
   sample=pd.concat(chunks,ignore_index=True)
  out[t]=sample;meta[t]={'population':n,'sample':len(sample),'dataframe_bytes':int(sample.memory_usage(index=True,deep=True).sum())}
 return out,meta

def timed(db,sql,reps=3):
 ts=[];value=None
 for _ in range(reps):
  value,dt,error=bm.execute(db,sql,30)
  if error:return None,None,error
  ts.append(dt)
 return float(value),statistics.median(ts),None

def run(dataset,sf):
 db=connect();start=time.perf_counter()
 if dataset=='imdb':
  tables={p.stem:pd.read_csv(p) for p in (R/'imdb').glob('*.csv')}
  if len(tables)!=6:raise RuntimeError('Run prepare_imdb.py first')
  domains={'movie':[('title','id')]+[(t,'movie_id') for t in tables if t!='title']}
  queries=[{'template':'job_light_'+str(i),'sql':q.strip()+';'} for i,q in enumerate((R/'job_light_queries.sql').read_text().split(';')) if q.strip()]
  manifest=json.loads((R/'imdb/manifest.json').read_text());modulus=manifest.get('retention_modulus',100)
  name='imdb_1pct' if modulus==100 else ('imdb_full' if modulus==1 else f'imdb_1in{modulus}');assert len(queries)==70
  for t,df in tables.items():db.register('input_df',df);db.execute(f'CREATE TABLE {t} AS SELECT * FROM input_df')
 else:
  db.execute("SET extension_directory='"+str(R/'extensions')+"'");db.execute("INSTALL tpch FROM 'https://extensions.duckdb.org'");db.execute('LOAD tpch');db.execute(f'CALL dbgen(sf={sf})')
  names=['orders','lineitem','customer','supplier','partsupp','nation'];tables={t:db.execute('SELECT * FROM '+t).df() for t in names}
  domains={'order':[('orders','o_orderkey'),('lineitem','l_orderkey')],'customer':[('customer','c_custkey'),('orders','o_custkey')],'supplier':[('supplier','s_suppkey'),('partsupp','ps_suppkey')],'nation':[('nation','n_nationkey'),('customer','c_nationkey')]}
  queries=workload_tpch();name='tpch_'+str(sf)
 db.execute('ANALYZE');prep=time.perf_counter()-start;out=dict(description=__doc__,dataset=name,engine=duckdb.__version__,load_seconds=prep,table_rows={t:len(d) for t,d in tables.items()},queries=[],configs=[])
 # Fresh truths; independently check direct SQL on the first query of each template.
 for i,q in enumerate(queries):
  sql=q['sql'];truth,dt,err=timed(db,grouped(sql,'truth',''),1)
  if err:raise RuntimeError((i,err))
  if dataset=='imdb' and i<5 or dataset!='imdb' and i<5:
   direct,_,err=timed(db,sql,1);assert not err and direct==truth,(i,direct,truth)
  plan=json.loads(db.execute('EXPLAIN (FORMAT JSON) '+sql).fetchone()[1]);native=bm.estimate_node(plan[0]);out['queries'].append(dict(query=i,**q,truth=truth,exact_seconds=dt,native_estimate=native))
 for K in [64,256]:
  start=time.perf_counter();aug,partmeta=make_partitions(tables,domains,K);parttime=time.perf_counter()-start
  for budget,kind,seeds in [(None,'full',[17])]+[(b,k,[17,29,43]) for b in [2048,8192] for k in ['uniform','stratified']]:
   for seed in seeds:
    start=time.perf_counter();syn,meta=samples(aug,budget,kind,seed);build=time.perf_counter()-start
    for t,df in syn.items():db.register('input_df',df);db.execute(f'CREATE OR REPLACE TABLE sample_{t} AS SELECT * FROM input_df')
    rows=[]
    for q in out['queries']:
     sql=grouped(q['sql'],'block','sample_');p,dt,err=timed(db,sql)
     row=dict(query=q['query'],estimate=p,seconds=dt,error=err)
     if K==256 and kind=='uniform':
      actual,at,ae=timed(db,grouped(q['sql'],'actual','sample_'));row.update(actual_key_estimate=actual,actual_key_seconds=at,actual_key_error=ae)
     rows.append(row)
    out['configs'].append(dict(K=K,budget=budget,kind=kind,seed=seed,partition_seconds=parttime,partitions=partmeta,sample_seconds=build,samples=meta,rows=rows))
    (R/(name+'_results.json')).write_text(json.dumps(out,indent=2));print(name,K,budget,kind,seed,flush=True)
 db.close()
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--dataset',choices=['imdb','tpch'],required=True);ap.add_argument('--sf',type=float,default=.01);args=ap.parse_args();run(args.dataset,args.sf)
