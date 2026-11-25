import duckdb,sqlglot,json,time,statistics,threading
from sqlglot import exp
from pathlib import Path
import numpy as np,pandas as pd
ROOT=Path(__file__).resolve().parent
USER={'users':['Id'],'posts':['OwnerUserId','LastEditorUserId'],'comments':['UserId'],'postHistory':['UserId'],'votes':['UserId'],'badges':['UserId']}
POST={'posts':['Id'],'comments':['PostId'],'postHistory':['PostId'],'votes':['PostId'],'postLinks':['PostId','RelatedPostId'],'tags':['ExcerptPostId']}
DOM={(t.lower(),a.lower()):d for d,cols in [('u',USER),('p',POST)] for t,aa in cols.items() for a in aa}

def conjuncts(e):
 if isinstance(e,exp.And):return conjuncts(e.this)+conjuncts(e.expression)
 return [e]

def parse(sql):
 stmt=sqlglot.parse_one(sql,read='postgres');tables={t.alias_or_name:t.name for t in stmt.find_all(exp.Table)}
 keys={a:set() for a in tables};local={a:[] for a in tables};joins=[];parent={}
 def find(x):
  parent.setdefault(x,x)
  if parent[x]!=x:parent[x]=find(parent[x])
  return parent[x]
 for e in conjuncts(stmt.args['where'].this):
  if isinstance(e,exp.EQ) and isinstance(e.this,exp.Column) and isinstance(e.expression,exp.Column) and e.this.table!=e.expression.table:
   a,b=e.this,e.expression;keys[a.table].add(a.name);keys[b.table].add(b.name);joins.append(e)
   x=(a.table,a.name);y=(b.table,b.name);parent[find(x)]=find(y)
  else:
   aliases={c.table for c in e.find_all(exp.Column)}
   if len(aliases)!=1:raise ValueError('Unsupported cross-table predicate')
   local[next(iter(aliases))].append(e)
 groups={}
 for pair in parent:groups.setdefault(find(pair),[]).append(pair)
 return stmt,tables,keys,local,joins,list(groups.values())

def grouped(sql,coarse=False):
 stmt,tables,keys,local,joins,groups=parse(sql);ctes=[]
 for alias,table in tables.items():
  kk=sorted(keys[alias]);selected=[];by=[]
  for key in kk:
   if coarse:
    if (table.lower(),key.lower()) not in DOM:raise ValueError('Unknown domain')
    selected += [f'{alias}.__b_{key} AS {key}',f'{alias}.__n_{key} AS __n_{key}'];by += [f'{alias}.__b_{key}',f'{alias}.__n_{key}']
   else:selected.append(f'{alias}.{key}');by.append(f'{alias}.{key}')
  selected.append('COUNT(*) AS __w');where=' AND '.join(e.sql(dialect='duckdb') for e in local[alias]) or 'TRUE'
  ctes.append(f'g_{alias} AS (SELECT '+','.join(selected)+f' FROM {table} {alias} WHERE {where}'+(' GROUP BY '+','.join(by) if by else '')+')')
 terms=[f'CAST({alias}.__w AS '+('DOUBLE' if coarse else 'HUGEINT')+')' for alias in tables]
 if coarse:
  for gr in groups:
   d=len({a for a,k in gr});a,k=gr[0];terms.append(f'POWER({a}.__n_{k},{1-d})')
 wh=' AND '.join(e.sql(dialect='duckdb') for e in joins) or 'TRUE'
 return 'WITH '+','.join(ctes)+' SELECT COALESCE(SUM('+ '*'.join(terms)+'),0) FROM '+','.join(f'g_{a} {a}' for a in tables)+' WHERE '+wh

def normal(sql):
 stmt,tables,keys,local,joins,groups=parse(sql)
 return tuple(sorted((a,t.lower()) for a,t in tables.items())),tuple(sorted(e.sql(dialect='duckdb') for e in conjuncts(stmt.args['where'].this)))

def load():
 db=duckdb.connect(':memory:');db.execute('SET threads=1');db.execute("SET memory_limit='1GB'")
 start=time.perf_counter()
 if not db.execute("select count(*) from information_schema.tables where table_schema='main'").fetchone()[0]:
  db.execute((ROOT/'data/stats.sql').read_text().replace('SERIAL','BIGINT'))
  for p in (ROOT/'data').glob('*.csv'):db.execute(f"COPY {p.stem} FROM '{p}' (FORMAT CSV, HEADER TRUE)")
 db.execute('ANALYZE');return db,time.perf_counter()-start

def partition(db):
 start=time.perf_counter();meta={}
 for domain,cols in [('u',USER),('p',POST)]:
  union=' UNION ALL '.join(f'SELECT {a} AS key FROM {t} WHERE {a} IS NOT NULL' for t,aa in cols.items() for a in aa)
  df=db.execute('SELECT key,count(*) frequency FROM ('+union+') GROUP BY key ORDER BY key').df();vals=df['key'].to_numpy();freq=df['frequency'].to_numpy();order=np.argsort(-freq,kind='stable');labels=np.empty(len(vals),np.int32)
  head=16;labels[order[:head]]=np.arange(head);tail=order[head:];labels[tail]=head+np.minimum(47,np.arange(len(tail))*48//max(1,len(tail)))
  sizes=np.bincount(labels,minlength=64);lookup=pd.DataFrame({'key':vals,'bucket':labels,'size':sizes[labels]});db.register('_map_input',lookup);db.execute(f'CREATE OR REPLACE TABLE map_{domain} AS SELECT * FROM _map_input');db.unregister('_map_input')
  meta[domain]=dict(values=len(vals),head=head,groups=64,map_bytes=int(lookup.memory_usage(index=False,deep=True).sum()))
  for t,aa in cols.items():
   for a in aa:
    existing={r[0].lower() for r in db.execute(f'DESCRIBE {t}').fetchall()}
    if ('__b_'+a).lower() not in existing:
     db.execute(f'ALTER TABLE {t} ADD COLUMN __b_{a} INTEGER');db.execute(f'ALTER TABLE {t} ADD COLUMN __n_{a} INTEGER')
    db.execute(f'UPDATE {t} SET __b_{a}=m.bucket,__n_{a}=m.size FROM map_{domain} m WHERE {t}.{a}=m.key')
 db.execute('ANALYZE');return meta,time.perf_counter()-start

def estimate_node(node):
 if node['name'] not in ['UNGROUPED_AGGREGATE','PROJECTION'] and 'Estimated Cardinality' in node['extra_info']:return float(node['extra_info']['Estimated Cardinality'])
 for child in node['children']:
  z=estimate_node(child)
  if z is not None:return z
 return None

def execute(db,sql,seconds=5):
 timer=threading.Timer(seconds,db.interrupt);timer.start();t=time.perf_counter()
 try:return db.execute(sql).fetchone()[0],time.perf_counter()-t,None
 except duckdb.InterruptException:return None,time.perf_counter()-t,'timeout'
 finally:timer.cancel()

def archived():
 files=list((ROOT/'archived').glob('*queries_*.txt'));sub=(ROOT/'archived/stats_CEB_sub_queries.sql').read_text().splitlines()
 index={normal(x.split('||')[0]):i for i,x in enumerate(sub) if x.strip()}
 models={p.stem.split('queries_')[-1]:[float(x.strip()) for x in p.read_text().splitlines() if x.strip()] for p in files}
 return index,models,len(sub)

def run():
 db,loadtime=load();meta,parttime=partition(db);official=[]
 for i,line in enumerate((ROOT/'stats_CEB.sql').read_text().splitlines()):
  label,sql=line.split('||',1);official.append((i,int(label),sql))
 index,models,subcount=archived();rows=[];audit={}
 for i,label,sql in official:
  stmt,tables,keys,local,joins,groups=parse(sql);audit[i]=dict(tables=len(tables),join_equalities=len(joins),join_variables=len(groups),two_key_atoms=sum(len(v)>1 for v in keys.values()),current_triangle_implementation_supported=False)
  coarse=grouped(sql,True);exact=grouped(sql,False)
  t=time.perf_counter();plan=json.loads(db.execute('EXPLAIN (FORMAT JSON) '+sql).fetchone()[1]);native_est=estimate_node(plan[0]);explain=time.perf_counter()-t
  # Exact grouped count is truth; verify native COUNT separately with a bounded runtime.
  truth,tgroup,err=execute(db,exact,10)
  if err:raise RuntimeError('Grouped exact timed out query'+str(i))
  if int(truth)!=label:raise RuntimeError(f'Official truth mismatch query{i}: {truth}!={label}')
  estim,tmodel,modelerr=execute(db,coarse,10)
  native,tnative,nerr=execute(db,sql,3)
  if native is not None:assert int(native)==int(truth)
  # Repeated trials: first is warmup; alternate grouped/coarse second and third.
  group_trials=[tgroup];model_trials=[tmodel];native_trials=[tnative] if nerr is None else []
  for rep in range(2):
   for method in (['group','coarse'] if rep%2==0 else ['coarse','group']):
    val,tv,e=execute(db,exact if method=='group' else coarse,10);assert e is None
    (group_trials if method=='group' else model_trials).append(tv)
   if nerr is None:
    val,tv,e=execute(db,sql,3)
    if e is None:native_trials.append(tv)
  key=normal(sql);pos=index.get(key);stored={name:pred[pos] for name,pred in models.items() if pos is not None and pos<len(pred)}
  row=dict(query=i,official_truth=label,truth=int(truth),tables=len(tables),join_variables=len(groups),native_estimate=native_est,native_explain_seconds=explain,coarse_estimate=float(estim),coarse_seconds=statistics.median(model_trials),grouped_exact_seconds=statistics.median(group_trials),native_count_seconds=statistics.median(native_trials) if native_trials else None,native_timeout=nerr,archived_subquery_position=pos,archived_estimates=stored,group_trials=group_trials,model_trials=model_trials,native_trials=native_trials,sql=sql,grouped_sql=exact,coarse_sql=coarse)
  rows.append(row)
  result=dict(engine=duckdb.__version__,sqlglot=sqlglot.__version__,threads=1,load_seconds=loadtime,partition_seconds=parttime,partition=meta,archived_subquery_lines=subcount,archived_lengths={k:len(v) for k,v in models.items()},audit=audit,rows=rows)
  (ROOT/'results.json').write_text(json.dumps(result,indent=2));print(i,len(tables),'truth',label,'times ms',round(row['grouped_exact_seconds']*1000,2),round(row['coarse_seconds']*1000,2),'native',round(tnative*1000,2),nerr,'archived',len(stored),flush=True)
 return result

if __name__=='__main__':run()
