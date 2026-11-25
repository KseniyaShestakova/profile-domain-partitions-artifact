"""Upstream LpBound Python frontend with its native OR-Tools solver.

Not the paper's C++ accelerated statistics lookup/LP construction pipeline.
"""
import __future__
import importlib.abc
import importlib.machinery
import json
import pickle
import sys
import time
from pathlib import Path
import duckdb
import numpy as np
from common import ROOT, sql


def berge_acyclic(query):
    parent={}
    def root(node):
        parent.setdefault(node,node)
        if parent[node]!=node:parent[node]=root(parent[node])
        return parent[node]
    for i,(_,_,axes,_) in enumerate(query[0]):
        for axis in set(axes):
            left,right=root(('relation',i)),root(('variable',axis))
            if left==right:return False
            parent[left]=right
    return True


class DeferredAnnotations(importlib.abc.MetaPathFinder):
    # Python 3.9 compatibility only; upstream annotations use Python 3.10 unions.
    def find_spec(self,fullname,path=None,target=None):
        if not fullname.startswith('lpbound'):return None
        spec=importlib.machinery.PathFinder.find_spec(fullname,path)
        if spec and spec.origin and spec.origin.endswith('.py'):
            class Loader(importlib.machinery.SourceFileLoader):
                def get_code(self,fullname):
                    return compile(self.get_data(self.path),self.path,'exec',flags=__future__.annotations.compiler_flag,dont_inherit=True)
            spec.loader=Loader(fullname,spec.origin)
        return spec


class Estimator:
    def __init__(self,tables,domains,training,directory,config):
        from adapters.learned import Names
        self.names=Names(tables);tables,domains=self.names.data(tables,domains)
        sys.path.insert(0,str(ROOT/'full_scale_benchmark/vendor/LpBound/src'))
        if sys.version_info<(3,10):sys.meta_path.insert(0,DeferredAnnotations())
        from lpbound.config.paths import LpBoundPaths
        from lpbound.config.lpbound_config import LpBoundConfig
        from lpbound.acyclic.lpbound import build_lpbound_statistics,estimate
        # Preserve 64-bit numeric inputs. Upstream's histogram DDL uses INT32
        # and FLOAT32 even when the input/schema values have greater precision.
        import re
        import lpbound.acyclic.stat_generator.main as generator
        original_execute=generator.execute_with_timing
        def wide_execute(commands,con):
            wide=[dict(c,sql=re.sub(r'\bFLOAT\b','DOUBLE',re.sub(r'\bINT\b','BIGINT',c['sql']))) for c in commands]
            return original_execute(wide,con)
        generator.execute_with_timing=wide_execute
        import lpbound.acyclic.join_graph.sql_parser as parser
        original_predicate=parser.build_predicate
        def numeric_predicate(column,kind,op,literal):
            predicate=original_predicate(column,kind,op,literal)
            if kind in ('float','int'):
                for attr in ('value','left_value','right_value'):
                    value=getattr(predicate,attr,None)
                    if value is not None:setattr(predicate,attr,float(value))
            return predicate
        parser.build_predicate=numeric_predicate
        import lpbound.acyclic.stat_fetcher.main as fetcher
        original_ids=fetcher.compute_predicate_ids
        def numeric_ids(con,graph):
            changed=[]
            for vertex in graph.vertices.values():
                for predicate in [*vertex.equalities,*vertex.inequalities]:
                    if predicate.value_type=='float':
                        changed.append(predicate);predicate.value_type='int'
            try:return original_ids(con,graph) # numeric SQL rendering, no integer cast
            finally:
                for predicate in changed:predicate.value_type='float'
        fetcher.compute_predicate_ids=numeric_ids
        from lpbound.duckdb_adapter.duckdb_manager import DatabaseManager
        original_connect=DatabaseManager.create_or_load_db
        def single_thread(manager,*args,**kwargs):
            connection=original_connect(manager,*args,**kwargs)
            connection.execute('SET threads=1');connection.execute("SET memory_limit='4GB'")
            return connection
        DatabaseManager.create_or_load_db=single_thread
        self.estimate_upstream=estimate
        name='local_benchmark'
        self.table_sizes={table:len(frame) for table,frame in tables.items()}
        counts_file=directory/'base_counts.json';counts_file.write_text(json.dumps(self.table_sizes))
        if config.get('load_state'):
            self.database=Path(config['load_state']);origin=self.database.parents[2]
            LpBoundPaths.DATA_DIR=origin/'lpdata';LpBoundPaths.SCHEMAS_DIR=origin/'schemas'
            LpBoundPaths.GENERATED_SQL_DIR=origin/'generated_sql'
            LpBoundPaths.WORKLOAD_TO_DB_MAP[name]=name;LpBoundPaths.CSV_DATA_DIR_MAP[name]=name
            self.config=LpBoundConfig(benchmark_name=name,num_mcvs=100,num_buckets=128,p_max=10)
            guard=origin/'selection_domains.pkl'
            self.guards=pickle.loads(guard.read_bytes()) if guard.exists() else {}
            self.metrics=dict(config['stored_metrics'])
            self.metrics['serialized_state_bytes']+=counts_file.stat().st_size-self.metrics.get('base_counts_bytes',0)
            self.metrics['base_counts_bytes']=counts_file.stat().st_size
            self.metrics['single_table_policy']='Total table cardinality is the conservative singleton bound; exact stored domain checks can prove zero'
            return
        LpBoundPaths.DATA_DIR=directory/'lpdata';LpBoundPaths.SCHEMAS_DIR=directory/'schemas'
        LpBoundPaths.GENERATED_SQL_DIR=directory/'generated_sql'
        for p in (LpBoundPaths.DATA_DIR/'duckdb',LpBoundPaths.SCHEMAS_DIR,LpBoundPaths.GENERATED_SQL_DIR):p.mkdir(parents=True)
        LpBoundPaths.WORKLOAD_TO_DB_MAP[name]=name;LpBoundPaths.CSV_DATA_DIR_MAP[name]=name
        self.database=LpBoundPaths.DATA_DIR/'duckdb'/f'{name}_duckdb.db'
        schema=dict(name=name,relations={},join_variables={},groupby_variables={},equality_predicate_variables={},range_predicate_variables={},fk_pk_joins_dict={})
        for t,df in tables.items():
            schema['relations'][t.upper()]={c.upper():('int' if np.all(df[c].dropna()==np.trunc(df[c].dropna())) else 'float') for c in df}
            schema['join_variables'][t.upper()]=sorted(set(c.upper() for roles in domains.values() for tt,c in roles if t==tt))
            schema['groupby_variables'][t.upper()]=[['*']]
            ints=list(schema['relations'][t.upper()])
            schema['equality_predicate_variables'][t.upper()]=ints
            schema['range_predicate_variables'][t.upper()]=ints
        (LpBoundPaths.SCHEMAS_DIR/(name+'_schema.json')).write_text(json.dumps(schema))
        con=duckdb.connect(str(self.database));con.execute('SET threads=1')
        for t,df in tables.items():
            con.register('frame',df);con.execute(f'CREATE TABLE "{t.upper()}" AS SELECT * FROM frame');con.unregister('frame')
        con.close()
        self.config=LpBoundConfig(benchmark_name=name,num_mcvs=100,num_buckets=128,p_max=10)
        tick=time.perf_counter()
        # Exact domain checks resolve empty predicates before the upstream MCV
        # renderer tries to convert a missing bucket ID to an integer.
        self.guards={}
        for table,frame in tables.items():
            for column in frame:
                values=frame[column].dropna()
                categories=values.unique() if values.nunique()<=100 else None
                self.guards[table,column]=(float(values.min()) if len(values) else None,
                                           float(values.max()) if len(values) else None,
                                           categories.tolist() if categories is not None else None)
        guard_path=directory/'selection_domains.pkl'
        with guard_path.open('wb') as stream:pickle.dump(self.guards,stream,pickle.HIGHEST_PROTOCOL)
        stages=build_lpbound_statistics(self.config);elapsed=time.perf_counter()-tick
        # Keep only tables used by the stats fetcher, not original DB or build aggregators.
        con=duckdb.connect(str(self.database))
        retained=[]
        for (table,) in con.execute('SHOW TABLES').fetchall():
            if table.lower()=='norms' or table.lower().endswith(('_mcv','_histogram')):
                retained.append(table)
        size=guard_path.stat().st_size+counts_file.stat().st_size
        for table in retained:
            file=directory/(table+'.parquet')
            con.execute(f'COPY "{table}" TO \'{file}\' (FORMAT PARQUET)');size+=file.stat().st_size
        # The online connection must not have access to source rows.
        con.execute(f"ATTACH '{directory / 'retained.duckdb'}' AS retained")
        for table in retained:con.execute(f'CREATE TABLE retained."{table}" AS SELECT * FROM "{table}"')
        con.execute('DETACH retained');con.close()
        self.database.replace(directory/'build_only.duckdb')
        (directory/'retained.duckdb').replace(self.database)
        size+=(LpBoundPaths.SCHEMAS_DIR/(name+'_schema.json')).stat().st_size
        self.metrics=dict(preprocessing_seconds=elapsed,preprocessing_stages=stages,
                          base_counts_bytes=counts_file.stat().st_size,
                          single_table_policy='Stored table-size bound with exact domain checks',
                          serialized_state_bytes=size,state_size_kind='compressed retained statistics tables plus schema/domain guards; source/build DB excluded',
                          implementation='Upstream Python frontend + native OR-Tools GLOP; not paper C++ accelerated frontend',
                          config='100 MCVs, 128 buckets, p=1..10 + 0/infinity; no FK-PK prejoin optimization; 64-bit numeric predicate adapter')
    def estimate(self,query):
        if not berge_acyclic(query):raise NotImplementedError('This LpBound adapter uses the Berge-acyclic solver')
        query=self.names.query(query)
        for table,_,_,predicates in query[0]:
            for column,op,value in predicates:
                if (table,column) not in self.guards:continue
                low,high,categories=self.guards[table,column]
                if low is None:return 0.
                empty=(op is np.equal and (not low<=value<=high or categories is not None and value not in categories) or
                       op is np.less and value<=low or op is np.less_equal and value<low or
                       op is np.greater and value>=high or op is np.greater_equal and value>high or
                       op is np.not_equal and low==high==value)
                if empty:return 0.
        if len(query[0])==1:return float(self.table_sizes[query[0][0][0]])
        statement=sql(query).replace('"','').upper()
        import re
        statement=re.sub(r'(-?\d+)\.0\b',r'\1',statement)
        return float(self.estimate_upstream(statement,self.config))
