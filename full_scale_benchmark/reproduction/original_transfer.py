"""Original estimators on supplied schemas; no algorithmic repairs or reduced samples.

Identifiers/CSV transport and schema declarations are supplied by this harness.
Unsupported upstream branches fail explicitly. Separate processes prevent imports
from different original artifacts from contaminating one another.
"""
import argparse
import builtins
import hashlib
import io
import os
import json
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
import time
import types

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
import run_one
from common import OPS
from adapters.learned import Names, relationships
import numpy as np


def export_source(method,directory):
    source=directory/'source'
    pins=json.loads((ROOT/'full_scale_benchmark/sources.json').read_text())
    if method=='bayescard':
        origin=ROOT/'full_scale_benchmark/results/bayescard_stats_original_20261110/source'
        shutil.copytree(origin,source)
    else:
        name={'deepdb':'DeepDB','factorjoin':'FactorJoin','lpbound':'LpBound'}[method]
        origin=ROOT/pins[name]['path'];source.mkdir()
        archive=directory/'source.tar'
        with archive.open('wb') as f:subprocess.run(['git','-C',str(origin),'archive',pins[name]['commit']],stdout=f,check=True)
        subprocess.run(['tar','-xf',str(archive),'-C',str(source)],check=True)
    patches=[]
    if method in ('deepdb','bayescard') and not (method=='bayescard' and os.environ.get('ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES')=='1'):
        path=source/('data_preparation/join_data_preparation.py' if method=='deepdb' else 'DataPrepare/join_data_preparation.py')
        before=path.read_bytes();after=before
        for key in ('left_attribute','right_attribute'):
            old=('df_samples.merge(next_table_data, right_index=True, left_on='+key+')').encode()
            new=('df_samples.rename_axis(None).merge(next_table_data, right_index=True, left_on='+key+')').encode()
            after=after.replace(old,new)
        if after!=before:
            path.write_bytes(after);patches.append('Pandas left-index-name transport compatibility; values/keys unchanged')
    sys.path.insert(0,str(source))
    (directory/'source_provenance.json').write_text(json.dumps(dict(method=method,origin=str(origin),patches=patches,
        files={str(p.relative_to(source)):hashlib.sha256(p.read_bytes()).hexdigest() for p in source.rglob('*.py')}),indent=2))
    return source


class Transport:
    def setup(self,tables,domains,directory,Graph,Table):
        self.names=Names(tables)
        tables,domains=self.names.data(tables,domains)
        rels=relationships(tables,domains);self.parents={};self.integrity=[]
        for child,fk,parent,pk in rels:
            missing=int((tables[child][fk].notna() & ~tables[child][fk].isin(tables[parent][pk])).sum())
            self.parents[child,fk]=(parent,pk);self.parents[parent,pk]=(parent,pk)
            self.integrity.append(dict(child=[child,fk],parent=[parent,pk],missing=missing))
        self.schema=Graph();data=directory/'data';data.mkdir()
        for table,frame in tables.items():
            keys=[pk for _,_,parent,pk in rels if parent==table]
            key=next(iter(dict.fromkeys(keys)),None)
            if key is None:
                key='rowidentity';frame=frame.assign(rowidentity=np.arange(len(frame)))
            path=data/(table+'.csv');frame.to_csv(path,index=False,header=False)
            self.schema.add_table(Table(table,primary_key=[key],attributes=list(frame.columns),
                no_compression=list(frame.columns),table_size=len(frame),csv_file_location=str(path)))
        for rel in rels:self.schema.add_relationship(*rel)
        self.invalid_parents={tuple(r['child']) for r in self.integrity if r['missing']}
        (directory/'schema.pkl').write_bytes(pickle.dumps(self.schema,pickle.HIGHEST_PROTOCOL))
        (directory/'transport.json').write_text(json.dumps(dict(tables=self.names.tables,columns=self.names.columns,integrity=self.integrity),indent=2))
        return tables,domains

    def statement(self,query,as_token=False):
        query=self.names.query(query);refs={};sources=[];preds=[];groups={}
        for i,(table,cols,axes,filters) in enumerate(query[0]):
            if table in refs:raise NotImplementedError('Upstream self-join support not assumed')
            alias='q'+chr(97+i);refs[table]=alias;sources.append(table+(' AS ' if as_token else ' ')+alias)
            for col,axis in zip(cols,axes):groups.setdefault(axis,[]).append((table,col,alias+'.'+col))
            for col,op,v in filters:
                v=float(v);preds.append(alias+'.'+col+' '+OPS[op]+' '+(str(int(v)) if v.is_integer() else repr(v)))
        for members in groups.values():
            parents={self.parents[t,c] for t,c,_ in members}
            if len(parents)!=1:raise NotImplementedError('Different PK roles')
            parent,col=next(iter(parents))
            if parent not in refs:
                if any((t,c) in self.invalid_parents for t,c,_ in members):raise NotImplementedError('Cannot add PK bridge with missing foreign keys')
                alias='bridge'+chr(97+len(refs));refs[parent]=alias;sources.append(parent+(' AS ' if as_token else ' ')+alias)
            elif not any(t==parent and c==col for t,c,_ in members):
                raise NotImplementedError('Separate parent alias required')
            anchor=refs[parent]+'.'+col
            preds.extend(ref+' = '+anchor for _,_,ref in members if ref!=anchor)
        return 'SELECT COUNT(*) FROM '+', '.join(sources)+(' WHERE '+' AND '.join(preds) if preds else '')+';'


class DeepDB(Transport):
    def __init__(self,tables,domains,training,directory,config):
        start=time.perf_counter();export_source('deepdb',directory)
        from ensemble_compilation.graph_representation import SchemaGraph,Table
        from data_preparation.prepare_single_tables import prepare_all_tables
        from data_preparation.join_data_preparation import prepare_sample_hdf
        from ensemble_creation.rdc_based import candidate_evaluation
        from ensemble_compilation.spn_ensemble import read_ensemble
        from evaluation.utils import parse_query
        from evaluation.cardinality_evaluation import GenCodeStats
        self.setup(tables,domains,directory,SchemaGraph,Table)
        hdf=directory/'hdf';hdf.mkdir();models=directory/'models';models.mkdir()
        prepare_all_tables(self.schema,str(hdf),csv_seperator=',',max_table_data=100000000)
        # Public README alternative, entirely upstream construction. The RDC
        # no-database path has an undefined logging variable in this release.
        from ensemble_creation.naive import naive_every_relationship_ensemble
        naive_every_relationship_ensemble(self.schema,str(hdf),1000000,str(models),'supplied',False,.3,100000000,10)
        self.rdc=None
        path=models/'ensemble_relationships_supplied_1000000.pkl' 
        self.ensemble=read_ensemble(str(path),build_reverse_dict=True);self.parse=parse_query;self.GenCodeStats=GenCodeStats
        self.metrics=dict(preprocessing_seconds=time.perf_counter()-start,serialized_state_bytes=sum(p.stat().st_size for p in (path,directory/'transport.json',directory/'schema.pkl')),
            implementation='Original naive_every_relationship_ensemble and interpreted inference; supplied schema; no database COUNT override',
            config='Public README relationship strategy, 1m sample cap, post_sampling10, RDCthreshold0.3',
            normalization='upstream estimated full-outer join size',source_schema='Supplied canonical numeric schema with reversible identifiers; no target-query training',
            inference_policy='Original non-RDC selection/max_variants1; cross-query expectation cache cleared')
        self.metrics['model_populations']=[dict(tables=sorted(s.table_set),population=float(s.full_join_size)) for s in self.ensemble.spns]
        named,_=self.names.data(tables,domains)
        audit=[]
        for rel in self.schema.relationships:
            foreign=named[rel.start][rel.start_attr];primary=named[rel.end][rel.end_attr]
            exact=len(foreign)+int((~primary.isin(foreign)).sum())
            model=next(s for s in self.ensemble.spns if s.relationship_set=={rel.identifier})
            audit.append(dict(relationship=rel.identifier,stored=float(model.full_join_size),exact_outer=exact))
            assert abs(model.full_join_size-exact)<1e-6*max(1,exact),audit[-1]
        self.metrics['normalization_audit']=audit
    def estimate(self,query):
        parsed=self.parse(self.statement(query),self.schema);self.ensemble.cached_expecation_vals.clear()
        return float(self.ensemble.cardinality(parsed,rdc_spn_selection=False,pairwise_rdc_path=None,merge_indicator_exp=True,max_variants=1,exploit_overlapping=True,return_factor_values=True,gen_code_stats=self.GenCodeStats())[2])


class BayesCard(Transport):
    def __init__(self,tables,domains,training,directory,config):
        start=time.perf_counter();export_source('bayescard',directory)
        from DataPrepare.graph_representation import SchemaGraph,Table
        from DataPrepare.prepare_single_tables import prepare_all_tables
        from DataPrepare.join_data_preparation import JoinDataPreparator
        from Models.Bayescard_BN import Bayescard_BN,build_meta_info
        from DataPrepare import query_prepare_BayesCard as parser
        self.setup(tables,domains,directory,SchemaGraph,Table)
        hdf=directory/'hdf';hdf.mkdir();models=directory/'models';models.mkdir()
        prepare_all_tables(self.schema,str(hdf),csv_seperator=',',max_table_data=20000000)
        prep=JoinDataPreparator(str(hdf/'meta_data.pkl'),self.schema,max_table_data=20000000)
        details=[]
        explicit_tpch_types=os.environ.get('ORIGINAL_BAYESCARD_EXPLICIT_TPCH_TYPES')=='1'
        if explicit_tpch_types:
            if 'orders' not in tables or 'o_orderdate' not in tables['orders']:
                raise ValueError('Explicit TPC-H types require the TPC-H schema')
            date_column=self.names.tables['orders']+'.'+self.names.columns['orders']['o_orderdate']
        for i,rel in enumerate(self.schema.relationships):
            df,meta,nulls,size=prep.generate_n_samples(10000000,relationship_list=[rel.identifier],post_sampling_factor=10)
            bn=Bayescard_BN(self.schema,[rel.identifier],table_set=set(),column_names=list(df.columns),full_join_size=len(df),table_meta_data=prep.table_meta_data,meta_types=meta,null_values=nulls,meta_info=build_meta_info(df.columns,nulls))
            attribute_types=None
            if explicit_tpch_types:
                # Public API configuration, identical at both scales. Retain
                # upstream defaults except for the numeric order-date field.
                attribute_types=bn.get_attr_type(df)
                if date_column in attribute_types:
                    attribute_types[date_column]='continuous'
            bn.build_from_data(df,attr_type=attribute_types,algorithm='chow-liu',max_parents=1,ignore_cols=['Id'],sample_size=200000)
            (models/f'{i}_chow-liu_1.pkl').write_bytes(pickle.dumps(bn,pickle.HIGHEST_PROTOCOL))
            details.append(dict(relationship=rel.identifier,sample_rows=len(df),upstream_full_join_estimate=size,notebook_population=len(df),explicit_attribute_types=attribute_types))
        self.models=str(models)+'/'
        self.ensemble=parser.load_ensemble(self.schema,self.models)
        scope=dict(parser.prepare_join_queries.__globals__);scope['load_ensemble']=lambda *a,**kw:self.ensemble
        scope['open']=lambda path,*a,**kw:io.StringIO(self.sql_text) if path=='<online-query>' else builtins.open(path,*a,**kw)
        self.prepare=types.FunctionType(parser.prepare_join_queries.__code__,scope,parser.prepare_join_queries.__name__,parser.prepare_join_queries.__defaults__)
        self.metrics=dict(preprocessing_seconds=time.perf_counter()-start,serialized_state_bytes=sum(p.stat().st_size for p in [*models.glob('*.pkl'),directory/'schema.pkl',directory/'transport.json']),
            implementation='Original advanced-branch STATS notebook construction transferred to supplied schema; original parser/planner/exact-jit',
            source_commit='9a0b6abf3041cd43dc7db22353993287344496f3',config='10m join sample cap,200k Chow-Liu learning; fresh table_set constructor argument; notebook full_join_size=len(sample) retained',models=details)
        if explicit_tpch_types:
            self.metrics['implementation']+='; explicit attr_type API: numerical order date continuous, other types upstream defaults; no source patches'
            self.metrics['attribute_type_policy']='Explicit full per-model dictionary; orders.o_orderdate continuous at both scales; remaining columns use upstream get_attr_type defaults'
    def estimate(self,query):
        self.sql_text=self.statement(query,True)+'\n'
        parsed,_=self.prepare(self.schema,self.models,None,'<online-query>',False,False)
        return float(self.ensemble.cardinality(self.ensemble.parse_query_all(parsed)[0]))


class FactorJoin(Transport):
    def __init__(self,tables,domains,training,directory,config):
        start=time.perf_counter();export_source('factorjoin',directory)
        from factorjoin_bridge import pair_bucket_views, dump_views
        from Schemas.graph_representation import SchemaGraph,Table
        from Evaluation.training import train_one_stats
        import Join_scheme.data_prepare as dp
        tables,domains=self.setup(tables,domains,directory,SchemaGraph,Table)
        # Only the schema provider changes; the original training bytecode and
        # binning/model/factor functions remain unchanged.
        dp.gen_job_light_imdb_schema=lambda _:self.schema
        frames={t:df.rename(columns={c:t+'.'+c for c in df}) for t,df in tables.items()}
        models=directory/'models';models.mkdir()
        bucket_method=os.environ.get('ORIGINAL_FACTORJOIN_BUCKET','greedy')
        bins=int(os.environ.get('ORIGINAL_FACTORJOIN_BINS','200'))
        train_one_stats('imdb-light',str(directory/'data/{}.csv'),str(models),n_bins=bins,n_dim_dist=2,bucket_method=bucket_method,seed=0,validate=False,actual_data=frames,save_bucket_bins=True)
        path=models/f'model_imdb-light_{bucket_method}_{bins}.pkl'
        self.model=pickle.loads(path.read_bytes())
        self.pair_views={}
        if any(len(bucket.id_attributes)>2 for bucket in self.model.table_buckets.values()):
            # Re-run the original preparation API to expose its original bin
            # assignments. Require byte-identical saved buckets; this is charged
            # to preprocessing, and no alternative binning is introduced.
            original_bins=(models/'imdb-light_buckets.pkl').read_bytes()
            np.random.seed(0)
            prepared,_,keys,base_buckets,_,_,sizes,_,_=dp.process_stats_data('imdb-light',str(directory/'data/{}.csv'),str(models),bins,bucket_method,True,actual_data=frames)
            assert (models/'imdb-light_buckets.pkl').read_bytes()==original_bins, 'Repeated original preprocessing changed the bins'
            for table,bucket in self.model.table_buckets.items():
                for key,values in bucket.oned_bin_modes.items():
                    np.testing.assert_array_equal(values,base_buckets[table].oned_bin_modes[key])
            groups=pickle.loads(original_bins)
            self.pair_views=pair_bucket_views(self.model,frames,prepared,keys,sizes,groups,dp.generate_table_buckets)
            dump_views(directory/'pair_bucket_views.pkl',self.pair_views)
            # Build-only audit input: not needed by online inference and excluded
            # from the inference-state metric, like source CSVs/training data.
            audit={t:dict(raw=frames[t][keys[t]],prepared=prepared[t][keys[t]]) for t in keys if len(keys[t])>2}
            (directory/'pair_view_build_audit.pkl').write_bytes(pickle.dumps(audit,pickle.HIGHEST_PROTOCOL))
        for bn in self.model.bns.values():bn.init_inference_method()
        self.metrics=dict(preprocessing_seconds=time.perf_counter()-start,serialized_state_bytes=path.stat().st_size+(directory/'transport.json').stat().st_size+(directory/'pair_bucket_views.pkl').stat().st_size if self.pair_views else path.stat().st_size+(directory/'transport.json').stat().st_size,
            implementation='Unchanged original training, binning, statistics and inference code; adapter return-1 sentinel guards and schema key-pair metadata views',config=f'{bucket_method}{bins},2-dimensional; original return-1 rejection retained; all schema key-pair views generated by original statistics API from identical original bins',
            adapter_policy='factorjoin_return_one_pair_views_v1',pair_bucket_views=len(self.pair_views),original_bin_rebuild_verified=bool(self.pair_views),
            state_size_kind='Original ensemble pickle + transport + all required key-pair bucket views; original saved buckets and raw/prepared audit frames are build-only')
    def estimate(self,query):
        from factorjoin_bridge import estimate
        statement=self.statement(query)
        if len(query[0])==1:
            t=self.names.tables[query[0][0][0]]
            if not query[0][0][3]:return float(self.model.bns[t].nrows)
            return estimate(self.model,statement,singleton_table=t)
        return estimate(self.model,statement,pair_views=self.pair_views)


def main():
    p=argparse.ArgumentParser();p.add_argument('dataset');p.add_argument('method',choices=['deepdb','bayescard','factorjoin']);p.add_argument('--output',required=True);p.add_argument('--limit',type=int,default=0);p.add_argument('--skip-execution',action='store_true');a=p.parse_args()
    if a.method=='factorjoin':sys.path.insert(0,str(ROOT/'full_scale_benchmark/reproduction/deps_factorjoin'))
    cls={'deepdb':DeepDB,'bayescard':BayesCard,'factorjoin':FactorJoin}[a.method]
    run_one.adapter=lambda _:cls
    args=argparse.Namespace(dataset=a.dataset,method=a.method,output=a.output,repeats=3,execution_repeats=3,query_timeout=60.,limit=a.limit,skip_execution=a.skip_execution,allow_inference_policy_change=False,reuse_result=None,walks=1000,seed=17,training_rows=10000000)
    code=run_one.run(args)
    # Upstream training can leave process pools alive. Clean them up only after
    # every result and timing has been saved; this is outside all measurements.
    from upstream_cleanup import close_training_pools
    close_training_pools()
    raise SystemExit(code)

if __name__=='__main__':main()
