"""Prepare shared, semantics-checked numeric inputs for upstream baselines."""
import sys,json,re
from pathlib import Path
R=Path(__file__).resolve().parent
sys.path.insert(0,str(R.parent/'benchmark_deps'))
import pandas as pd
import duckdb
COLS={'orders':['o_orderkey','o_custkey','o_orderdate','o_totalprice'],'lineitem':['l_orderkey','l_quantity','l_discount'],'customer':['c_custkey','c_nationkey','c_mktsegment'],'supplier':['s_suppkey','s_acctbal'],'partsupp':['ps_suppkey','ps_availqty'],'nation':['n_nationkey','n_regionkey']}
REL=[['lineitem','l_orderkey','orders','o_orderkey'],['orders','o_custkey','customer','c_custkey'],['partsupp','ps_suppkey','supplier','s_suppkey'],['customer','c_nationkey','nation','n_nationkey']]
for name in ['imdb_1pct','tpch_0.01','tpch_0.1']:
 out=R/'baseline_data'/name;out.mkdir(parents=True,exist_ok=True)
 src=json.loads((R/(name+'_results.json')).read_text());db=duckdb.connect();db.execute('SET threads=1')
 if name.startswith('imdb'):
  tables={p.stem:pd.read_csv(p) for p in (R/'imdb').glob('*.csv')};rels=[[t,'movie_id','title','id'] for t in tables if t!='title'];mapping={}
 else:
  db.execute("SET extension_directory='"+str(R/'extensions')+"'");db.execute('LOAD tpch');db.execute('CALL dbgen(sf='+name.split('_')[1]+')')
  tables={t:db.execute('SELECT '+','.join(cols)+' FROM '+t).df() for t,cols in COLS.items()};rels=REL
  tables['orders']['o_orderdate']=(tables['orders']['o_orderdate']-pd.Timestamp('1970-01-01')).dt.days
  mapping={v:i for i,v in enumerate(sorted(tables['customer']['c_mktsegment'].unique()))};tables['customer']['c_mktsegment']=tables['customer']['c_mktsegment'].map(mapping)
 for t,df in tables.items():
  df.to_csv(out/(t+'.csv'),index=False);db.register('frame',df);db.execute('CREATE OR REPLACE TABLE enc_'+t+' AS SELECT * FROM frame')
 queries=[]
 for q in src['queries']:
  sql=q['sql'];sql=re.sub(r"DATE '([0-9-]+)'",lambda m:str((pd.Timestamp(m[1])-pd.Timestamp('1970-01-01')).days),sql)
  for v,i in mapping.items():sql=sql.replace("'"+v+"'",str(i))
  check=sql
  for t in tables:check=re.sub(r'\b'+t+r'\b','enc_'+t,check)
  truth=db.execute(check).fetchone()[0];assert truth==q['truth'],(name,q['query'],truth,q['truth'])
  queries.append(dict(q,encoded_sql=sql))
 (out/'manifest.json').write_text(json.dumps(dict(dataset=name,relationships=rels,columns={t:list(d.columns) for t,d in tables.items()},table_rows={t:len(d) for t,d in tables.items()},category_encoding=mapping,queries=queries),indent=2))
 print(name,'verified',len(queries),flush=True)
