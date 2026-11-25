"""Original advanced-branch BayesCard STATS inference with a minimal SQL/IO wrapper.

No model/parser/planner algorithm is patched. Foreign-key joins are expressed
through their original declared PK only after verifying PK uniqueness and FK
inclusion on the actual database. This retains SQL bag cardinalities.
"""
import argparse
import builtins
import io
import json
import os
from pathlib import Path
import sys
import time
import types

os.environ['TZ']='UTC'
time.tzset()
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import run_one
from common import OPS
from datetime import datetime,timezone


class OriginalStatsBayesCard:
    def __init__(self,tables,domains,training,directory,config,artifact,isolated_table_sets=False):
        self.artifact=artifact
        sys.path.insert(0,str(artifact/'source'))
        from DataPrepare.schemas import gen_stats_light_schema
        from DataPrepare import query_prepare_BayesCard as parser
        self.schema=gen_stats_light_schema(str(artifact/'data/{}.csv'))
        model_dir=artifact/('models_isolated' if isolated_table_sets else 'models')
        self.models=str(model_dir)+'/'
        self.ensemble=parser.load_ensemble(self.schema,self.models)
        assert len(self.ensemble.bns)==len(self.schema.relationships)==11
        self.parents={}
        self.integrity=[]
        for rel in self.schema.relationships:
            key=(rel.start,rel.start_attr);parent=(rel.end,rel.end_attr)
            self.parents[key]=parent;self.parents[parent]=parent
            pk=tables[rel.end][rel.end_attr];fk=tables[rel.start][rel.start_attr]
            assert pk.notna().all() and pk.is_unique,parent
            missing=int((fk.notna()&~fk.isin(pk)).sum())
            assert missing==0,(key,parent,missing)
            self.integrity.append(dict(child=key,parent=parent,missing=missing,pk_unique=True))
        (directory/'referential_integrity.json').write_text(json.dumps(self.integrity,indent=2))
        scope=dict(parser.prepare_join_queries.__globals__)
        scope['load_ensemble']=lambda *a,**kw:self.ensemble
        scope['open']=lambda path,*a,**kw:io.StringIO(self.statement) if path=='<online-query>' else builtins.open(path,*a,**kw)
        self.prepare=types.FunctionType(parser.prepare_join_queries.__code__,scope,parser.prepare_join_queries.__name__,parser.prepare_join_queries.__defaults__)
        stages={name:json.loads((artifact/(name+('_isolated' if name=='train' and isolated_table_sets else '')+'.json')).read_text()) for name in ('prepare','train')}
        self.metrics=dict(preprocessing_seconds=sum(s['seconds'] for s in stages.values()),
            preprocessing_stages={k:v['seconds'] for k,v in stages.items()},
            preprocessing_complete=True,
            preprocessing_note='Original full-data HDF/fanout preparation and eleven relationship BNs per STATS notebook; includes source timestamp/header conversion and serialization, excludes Python imports and online state loading. No published planner metadata reused.',
            serialized_state_bytes=sum(p.stat().st_size for p in model_dir.glob('*.pkl')),
            state_size_kind='All eleven upstream BN pickles; schema is upstream code; no training HDF required at inference.',
            constructor_fresh_table_set=isolated_table_sets,
            implementation='Unmodified advanced-branch BayesCard STATS notebook pipeline, Chow-Liu sample_size=200000, exact-jit',
            source_commit='9a0b6abf3041cd43dc7db22353993287344496f3',
            wrapper='Original parser/planner bytecode, cached model IO only. SQL adds declared PK bridges only under verified exact FK inclusion and PK uniqueness; parsing, SQL serialization and BN decoding are timed.')

    def statement_for(self,query):
        atoms=query[0];sources=[];predicates=[];groups={};refs={}
        for i,(table,cols,axes,filters) in enumerate(atoms):
            alias='q'+chr(97+i);sources.append(table+' AS '+alias);refs[table]=alias
            for col,v in zip(cols,axes):groups.setdefault(v,[]).append((table,col,alias+'.'+col))
            for col,op,value in filters:
                if col.endswith('Date'):
                    value="'"+datetime.fromtimestamp(float(value)/1e6,timezone.utc).strftime('%Y-%m-%d %H:%M:%S')+"'::timestamp"
                else:value=str(int(value)) if float(value).is_integer() else repr(float(value))
                predicates.append(alias+'.'+col+OPS[op]+value)
        for members in groups.values():
            parents={self.parents[(t,c)] for t,c,_ in members}
            assert len(parents)==1,parents
            parent,col=next(iter(parents))
            if parent in refs and not any(t==parent and c==col for t,c,_ in members):
                raise NotImplementedError('A distinct parent alias is required; upstream self-join support is not assumed')
            if parent not in refs:
                alias='bridge'+chr(97+len(refs));refs[parent]=alias;sources.append(parent+' AS '+alias)
            anchor=refs[parent]+'.'+col
            for t,c,ref in members:
                if ref!=anchor:predicates.append(ref+'='+anchor)
        return 'SELECT COUNT(*) FROM '+', '.join(sources)+(' WHERE '+' AND '.join(predicates) if predicates else '')+';'

    def estimate(self,query):
        self.statement=self.statement_for(query)+'\n'
        parsed,_=self.prepare(self.schema,self.models,None,'<online-query>',False,False)
        decoded=self.ensemble.parse_query_all(parsed)
        return self.ensemble.cardinality(decoded[0])


def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);p.add_argument('--output',required=True);p.add_argument('--limit',type=int,default=0);p.add_argument('--skip-execution',action='store_true');p.add_argument('--execution-repeats',type=int,default=3);p.add_argument('--isolated-table-sets',action='store_true');a=p.parse_args()
    run_one.adapter=lambda method:lambda *args:OriginalStatsBayesCard(*args,artifact=a.artifact.resolve(),isolated_table_sets=a.isolated_table_sets)
    settings=argparse.Namespace(dataset='stats',method='bayescard',output=a.output,repeats=3,execution_repeats=a.execution_repeats,query_timeout=60.,limit=a.limit,skip_execution=a.skip_execution,allow_inference_policy_change=False,reuse_result=None,walks=1000,seed=17,training_rows=200000)
    raise SystemExit(run_one.run(settings))

if __name__=='__main__':main()
