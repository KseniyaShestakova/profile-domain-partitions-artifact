"""Unmodified LpBound statistics/inference on a supplied canonical schema."""
import argparse,base64,contextlib,hashlib,json,pickle,subprocess,sys,time,traceback
from pathlib import Path
from repro_paths import executable, configure
configure()
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from lpbound_transport_contract import sql,OPS,Names,relationships
import numpy as np
import duckdb

class Estimator:
 def __init__(self,tables,domains,training,directory,config):
  tick=time.perf_counter();self.names=Names(tables);tables,domains=self.names.data(tables,domains)
  self.numeric_encoding=None
  if config.get('numeric_encoding')=='rank':
   from lpbound_numeric_encoding import RankEncoding
   self.numeric_encoding=RankEncoding(tables,domains)
   tables=self.numeric_encoding.encode_tables(tables)
   self.numeric_encoding.save(directory/'numeric_encoding.pkl')
  source=ROOT/'full_scale_benchmark/vendor/LpBound'
  provenance=dict(commit=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip(),
      files={str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (source/'src').rglob('*.py')},
      python=sys.version,duckdb=duckdb.__version__,algorithm_patches=[])
  assert not subprocess.check_output(['git','-C',str(source),'diff','HEAD','--','src'],text=True),'LpBound algorithm source must be unchanged'
  (directory/'lpbound_source_provenance.json').write_text(json.dumps(provenance,indent=2))
  sys.path[:0]=[str(ROOT/'full_scale_benchmark/vendor/LpBound/src'),str(ROOT/'full_scale_benchmark/vendor/LpBound')]
  from lpbound.config.paths import LpBoundPaths as paths
  from lpbound.config.lpbound_config import LpBoundConfig
  from lpbound.acyclic.lpbound import build_lpbound_statistics,estimate
  from lpbound.duckdb_adapter.duckdb_manager import DatabaseManager
  connect=DatabaseManager.create_or_load_db
  def limited(manager,*a,**kw):
   con=connect(manager,*a,**kw);con.execute('SET threads=1');con.execute("SET memory_limit='8GB'");return con
  DatabaseManager.create_or_load_db=limited
  name='supplied';paths.DATA_DIR=directory/'lpdata';paths.SCHEMAS_DIR=directory/'schemas';paths.GENERATED_SQL_DIR=directory/'sql'
  for p in (paths.DATA_DIR/'duckdb',paths.SCHEMAS_DIR,paths.GENERATED_SQL_DIR):p.mkdir(parents=True)
  paths.WORKLOAD_TO_DB_MAP[name]=name;paths.CSV_DATA_DIR_MAP[name]=name
  self.db=paths.DATA_DIR/'duckdb'/f'{name}_duckdb.db'
  schema=dict(name=name,relations={},join_variables={},groupby_variables={},equality_predicate_variables={},range_predicate_variables={},fk_pk_joins_dict={})
  self.counts={t:len(df) for t,df in tables.items()}
  for t,df in tables.items():
   schema['relations'][t.upper()]={c.upper():('int' if np.all(df[c].dropna()==np.trunc(df[c].dropna())) else 'float') for c in df}
   schema['join_variables'][t.upper()]=sorted({c.upper() for roles in domains.values() for tt,c in roles if t==tt})
   schema['groupby_variables'][t.upper()]=[['*']]
   schema['equality_predicate_variables'][t.upper()]=list(schema['relations'][t.upper()])
   schema['range_predicate_variables'][t.upper()]=list(schema['relations'][t.upper()])
  # Declare only verified PK/FK dependencies. Nonunique SKEW join roles remain
  # join variables without invented functional dependencies.
  pk_domains={d:roles for d,roles in domains.items() if any(tables[t][c].notna().all() and tables[t][c].is_unique for t,c in roles)}
  for child,fk,parent,pk in relationships(tables,pk_domains):
   schema['fk_pk_joins_dict'].setdefault(child.upper(),[]).append(dict(pk_relation=parent.upper(),fk=fk.upper(),pk=pk.upper()))
  schema_path=paths.SCHEMAS_DIR/(name+'_schema.json');schema_path.write_text(json.dumps(schema))
  con=duckdb.connect(str(self.db));con.execute('SET threads=1')
  for t,df in tables.items():con.register('frame',df);con.execute(f'CREATE TABLE "{t.upper()}" AS SELECT * FROM frame');con.unregister('frame')
  con.close();self.config=LpBoundConfig(benchmark_name=name,num_mcvs=5000,num_buckets=128,p_max=10)
  stages=build_lpbound_statistics(self.config)
  self.estimate_original=estimate
  # Original stats-only deployment, including indexes, using upstream suffixes.
  deploy=directory/'deployment.duckdb';con=duckdb.connect(str(deploy));con.execute(f"ATTACH '{self.db}' AS original (READ_ONLY)")
  kept=[]
  for table,ddl in con.execute("SELECT table_name,sql FROM duckdb_tables() WHERE database_name='original'").fetchall():
   if table.lower()=='norms' or table.lower().endswith(('_mcv','_histogram')):
    con.execute(ddl);con.execute('INSERT INTO "'+table+'" SELECT * FROM original."'+table+'"');kept.append(table)
  for table,ddl in con.execute("SELECT table_name,sql FROM duckdb_indexes() WHERE database_name='original'").fetchall():
   if table in kept:con.execute(ddl)
  con.execute('CHECKPOINT');con.close()
  if not kept:raise RuntimeError('No original statistics discovered for deployment')
  self.db.rename(directory/'build_only.duckdb');deploy.rename(self.db)
  counts=directory/'base_counts.json';counts.write_text(json.dumps(self.counts))
  transport=directory/'transport.json';transport.write_text(json.dumps(dict(tables=self.names.tables,columns=self.names.columns)))
  self.metrics=dict(preprocessing_seconds=time.perf_counter()-tick,preprocessing_stages=stages,serialized_state_bytes=self.db.stat().st_size+counts.stat().st_size+transport.stat().st_size+schema_path.stat().st_size,
   implementation='Original Python frontend/statistics generator/OR-Tools; schema declaration and data transport only',config='5000MCV,128buckets,pmax10,declared FK-PK joins; no numeric/empty-support/statistics algorithm patches',singleton_extension='Stored unfiltered base-table count bound',state_size_kind='Statistics-only DuckDB database, schema, identifier map and base counts')
  if self.numeric_encoding:
   self.metrics['serialized_state_bytes']+=(directory/'numeric_encoding.pkl').stat().st_size
   self.metrics.update(numeric_encoding='rank',numeric_encoding_policy='Shared join-role dictionaries; observed values even, unseen literal insertion gaps odd; NULL preserved; no rounding or oracle estimates',
      numeric_encoding_bytes=(directory/'numeric_encoding.pkl').stat().st_size,
      state_size_kind='Statistics-only DuckDB database, schema, identifiers, base counts and all online numeric dictionaries')
 def estimate(self,query):
  q=self.names.query(query)
  if len(q[0])==1:return float(self.counts[q[0][0][0]])
  if self.numeric_encoding:return float(self.estimate_original(self.numeric_encoding.statement(q,OPS),self.config))
  import re
  statement=re.sub(r'(?<=[<>= ])(-?\d+)\.0(?=\s|$)',r'\1',sql(q).replace('"',''))
  return float(self.estimate_original(statement,self.config))

class WorkerEstimator:
 """Keep original LpBound dependencies separate from the shared executor."""
 def __init__(self,tables,domains,training,directory,config):
  tick=time.perf_counter()
  payload=directory/'worker_input.pkl'
  payload.write_bytes(pickle.dumps((tables,domains,config.get('numeric_encoding')),pickle.HIGHEST_PROTOCOL))
  self.log=(directory/'original_worker.log').open('w')
  self.process=subprocess.Popen([executable('statistics_python'),str(Path(__file__)),
      '--worker',str(payload),str(directory)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=self.log,text=True,bufsize=1)
  try:
   self.metrics=self.receive()['metrics']
  except Exception:
   self.close();raise
  self.metrics['original_worker_preprocessing_seconds']=self.metrics['preprocessing_seconds']
  self.metrics['preprocessing_seconds']=time.perf_counter()-tick
  self.metrics['execution_transport']='Original LpBound worker with pinned DuckDB 0.10.1; shared optimizer/executor remains DuckDB 1.4.5. IPC is timed.'
 def receive(self):
  line=self.process.stdout.readline()
  if not line:raise RuntimeError('LpBound worker exited; see original_worker.log')
  response=json.loads(line)
  if 'error' in response:raise RuntimeError(response['error'])
  return response
 def estimate(self,query):
  self.process.stdin.write(base64.b64encode(pickle.dumps(query)).decode()+'\n');self.process.stdin.flush()
  return self.receive()['estimate']
 def close(self):
  if self.process.poll() is None:
   self.process.stdin.close()
   try:self.process.wait(timeout=10)
   except subprocess.TimeoutExpired:self.process.terminate();self.process.wait()
  self.log.close()

def worker():
 payload,directory=map(Path,sys.argv[2:]);out=sys.stdout
 with contextlib.redirect_stdout(sys.stderr):
  try:
   tables,domains,encoding=pickle.loads(payload.read_bytes());model=Estimator(tables,domains,[],directory,dict(numeric_encoding=encoding))
   del tables,domains
   print(json.dumps({'metrics':model.metrics}),file=out,flush=True)
  except Exception:
   print(json.dumps({'error':traceback.format_exc()}),file=out,flush=True);return
  for line in sys.stdin:
   try:response={'estimate':model.estimate(pickle.loads(base64.b64decode(line)))}
   except Exception:response={'error':traceback.format_exc()}
   print(json.dumps(response),file=out,flush=True)

def main():
 import run_one
 p=argparse.ArgumentParser();p.add_argument('dataset');p.add_argument('--output',required=True);p.add_argument('--numeric-encoding',choices=['rank']);a=p.parse_args()
 def adapter(_):
  def build(tables,domains,training,directory,config):
   return WorkerEstimator(tables,domains,training,directory,dict(config,numeric_encoding=a.numeric_encoding))
  return build
 run_one.adapter=adapter
 args=argparse.Namespace(dataset=a.dataset,method='lpbound',output=a.output,repeats=3,execution_repeats=3,query_timeout=60.,limit=0,skip_execution=False,allow_inference_policy_change=False,reuse_result=None,walks=1000,seed=17,training_rows=10000000)
 raise SystemExit(run_one.run(args))
if __name__=='__main__':
 if len(sys.argv)>1 and sys.argv[1]=='--worker':worker()
 else:main()
