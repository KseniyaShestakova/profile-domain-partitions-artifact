"""Schema adapters to upstream models; no archived predictions are used."""
import json
import pickle
import sys
import time
import numpy as np
import pandas as pd
from common import ROOT, sql


def legacy_sql(query, parents=()):
    """Equivalent equality tree anchored on a declared PK when it is present."""
    from common import OPS
    atoms=query[0];sources=[];conditions=[];roles={}
    for i,(table,cols,axes,preds) in enumerate(atoms):
        alias=chr(97+i);sources.append(table+' '+alias)
        for col,axis in zip(cols,axes):roles.setdefault(axis,[]).append((table,col,alias+'.'+col))
        for col,op,value in preds:conditions.append(alias+'.'+col+' '+OPS[op]+' '+repr(float(value)))
    for values in roles.values():
        anchor=next((v for v in values if v[:2] in parents),values[0])
        conditions.extend(v[2]+'='+anchor[2] for v in values if v is not anchor)
    return 'SELECT COUNT(*) FROM '+', '.join(sources)+' WHERE '+(' AND '.join(conditions) or 'TRUE')


class Names:
    """Reversible identifier mapping for legacy parsers (reserved words, dates)."""
    def __init__(self,tables):
        self.tables={t:'table'+chr(97+i) for i,t in enumerate(tables)}
        self.columns={t:{c:'col'+chr(97+i//26)+chr(97+i%26) for i,c in enumerate(df)} for t,df in tables.items()}
    def data(self,tables,domains):
        return ({self.tables[t]:df.rename(columns=self.columns[t]) for t,df in tables.items()},
                {d:[(self.tables[t],self.columns[t][c]) for t,c in roles] for d,roles in domains.items()})
    def query(self,q):
        atoms,domains,degrees=q
        return ([(self.tables[t],[self.columns[t][c] for c in cols],axes,
                  [(self.columns[t][c],op,v) for c,op,v in preds]) for t,cols,axes,preds in atoms],domains,degrees)


def compatibility():
    # Upstream newer FactorJoin expects pomegranate's new private module even
    # for legacy 0.14.9. Delegate to the installed legacy public Chow-Liu API.
    import importlib.util
    import types
    import pomegranate
    if importlib.util.find_spec('pomegranate.bayesian_network') is None:
        module=types.ModuleType('pomegranate.bayesian_network')
        def learn(data,algorithm,max_parents,root):
            return pomegranate.BayesianNetwork.from_samples(data.numpy(),algorithm=algorithm,max_parents=max_parents,root=root,n_jobs=1).structure
        module._learn_structure=learn
        sys.modules[module.__name__]=module
    # The upstream preparation pipeline only writes/reads complete df tables.
    # Portable pickle intermediates preserve those frames without requiring HDF5.
    # They are temporary build artifacts, not the measured inference state.
    def write_frame(frame,path,key='df',**kwargs):
        if key!='df':raise ValueError('Unexpected HDF key')
        frame.to_pickle(path)
    def read_frame(path,key='df',**kwargs):
        if key!='df':raise ValueError('Unexpected HDF key')
        return pd.read_pickle(path)
    pd.DataFrame.to_hdf=write_frame
    pd.read_hdf=read_frame


def relationships(tables, domains):
    result=[]
    for roles in domains.values():
        unique=[(t,c) for t,c in roles if tables[t][c].notna().all() and tables[t][c].is_unique]
        if not unique: raise NotImplementedError('Schema adapter requires a verified primary-key role for each join domain')
        parent=unique[0]
        for child in roles:
            if child!=parent: result.append((*child,*parent))
    return result


def schema_for(tables,domains,directory,Graph,Table,header=True,write_csv=True):
    relations=relationships(tables,domains);s=Graph()
    for t,df in tables.items():
        pk=sorted(set(r[3] for r in relations if r[2]==t))
        columns=list(df.columns)
        if not pk:
            columns.append('__rowid');pk=['__rowid']
            if write_csv:df=df.assign(__rowid=np.arange(len(df)))
        path=directory/(t+'.csv')
        if write_csv:df.to_csv(path,index=False,header=header)
        s.add_table(Table(t,attributes=columns,primary_key=pk,table_size=len(df),csv_file_location=str(path)))
    for r in relations:s.add_relationship(*r)
    return s


class FactorJoin:
    def __init__(self,tables,domains,training,directory,config):
        compatibility()
        self.names=Names(tables);tables,domains=self.names.data(tables,domains)
        self.parents={r[2:] for r in relationships(tables,domains)}
        sys.path.insert(0,str(ROOT/'certification_50pct/FactorJoin'))
        from Evaluation.training import train_one_stats
        import Join_scheme.data_prepare as dp
        import Join_scheme.binning as binning
        from adapters.membership import NumpyMembership
        binning.np=NumpyMembership()
        from Schemas.graph_representation import SchemaGraph, Table
        # Upstream's two-child tensor branch iterates integer dimensions.
        # Repair the two missing range() calls without changing its contraction.
        import inspect,textwrap
        import Pgmpy.inference.ExactInference as exact
        source=textwrap.dedent(inspect.getsource(exact.VariableEliminationJIT.query_id_prob))
        source=source.replace('for j in n:', 'for j in range(n):').replace('for j in m:', 'for j in range(m):')
        repaired={};exec(compile(source,exact.__file__,'exec'),exact.__dict__,repaired)
        exact.VariableEliminationJIT.query_id_prob=repaired['query_id_prob']
        from BayesCard.Models.Bayescard_BN import Bayescard_BN
        original_id_query=Bayescard_BN.query_id_prob
        def id_query(bn,query,id_attrs,n_distinct=None,return_prob=False,reshape=True):
            if n_distinct is None:query,n_distinct=bn.query_decoding(query)
            if query is None:
                # The scalar upstream query already returns zero for empty
                # evidence support; apply the same rule to its join factor.
                return id_attrs,np.zeros(tuple(bn.bin_size[c] for c in id_attrs))
            return original_id_query(bn,query,id_attrs,n_distinct,return_prob,reshape)
        Bayescard_BN.query_id_prob=id_query
        original=binning.equal_freq_binning
        def compatible(*args,**kwargs):
            value=original(*args,**kwargs)
            return_bucket=kwargs.get('return_bucket',args[4] if len(args)>4 else True)
            return (value.bins,value.bin_means) if not return_bucket and isinstance(value,binning.Bucket) else value
        binning.equal_freq_binning=compatible
        original_greedy=binning.greedy_bucketize
        def greedy(data,sample_rate,n_bins=30,primary_keys=[],return_data=True):
            # All-PK groups still need a partition; treat one unique key as the
            # frequency source (all frequencies are one), retaining the others.
            if data and all(k in primary_keys for k in data):
                primary_keys=[k for k in primary_keys if k!=next(iter(data))]
            return original_greedy(data,sample_rate,n_bins,primary_keys,return_data)
        binning.greedy_bucketize=greedy
        dp.greedy_bucketize=greedy
        original_table_buckets=dp.generate_table_buckets
        def table_buckets(data,binned,key_attrs,sizes,modes,optimal):
            from itertools import combinations
            result=original_table_buckets(data,binned,key_attrs,sizes,modes,optimal)
            for table,keys in key_attrs.items():
                if len(keys)<=2:continue
                result[table].pairwise_buckets={}
                for pair in combinations(sorted(keys),2):
                    bucket=original_table_buckets({table:data[table]},binned,{table:list(pair)},sizes,modes,optimal)[table]
                    result[table].pairwise_buckets[pair]=bucket
            return result
        dp.generate_table_buckets=table_buckets
        raw=directory/'raw';raw.mkdir();models=directory/'models';models.mkdir()
        # Shared source ingestion/CSV export is outside algorithm time.
        s=schema_for(tables,domains,raw,SchemaGraph,Table,write_csv=False)
        dp.gen_job_light_imdb_schema=lambda _:s
        frames={t:df.rename(columns={c:t+'.'+c for c in df}) for t,df in tables.items()}
        start=time.perf_counter()
        train_one_stats('imdb-light',str(raw),str(models),n_bins=200,n_dim_dist=2,seed=0,validate=False,actual_data=frames)
        elapsed=time.perf_counter()-start
        path=models/'model_imdb-light_greedy_200.pkl'
        with path.open('rb') as f:self.model=pickle.load(f)
        for t,bn in self.model.bns.items():
            for c in bn.id_attributes:
                if frames[t][c].notna().all() and (frames[t][c]>=0).all():
                    bn.id_exist_null[c]=False;bn.id_value_position[c]=bn.encoding[c]
            bn.init_inference_method()
        self.metrics=dict(preprocessing_seconds=elapsed,serialized_state_bytes=path.stat().st_size,
                          state_size_kind='upstream serialized inference model',config='greedy 200 bins, 2-dimensional factors; small-domain/bin-zero/empty-support repairs; all key-pair bucket modes; exact bounded-domain isin acceleration')
    def estimate(self,query):
        query=self.names.query(query)
        statement=legacy_sql(query,self.parents)
        if len(query[0])==1:
            table=query[0][0][0]
            if not query[0][0][3]:return float(self.model.bns[table].nrows)
            _,conditions,_,_=self.model.parse_query_simple(statement)
            return float(self.model.bns[table].query(conditions.get(table,{})))
        import copy
        _,_,_,keys=self.model.parse_query_simple(statement)
        if keys is None:raise NotImplementedError('FactorJoin SQL adapter could not construct this query')
        saved={}
        try:
            for table,attrs in keys.items():
                if len(attrs)>2:raise NotImplementedError('Upstream FactorJoin factor inference supports at most two distinct join keys per table')
                bucket=self.model.table_buckets[table]
                if len(attrs)==2 and hasattr(bucket,'pairwise_buckets'):
                    saved[table]=bucket
                    self.model.table_buckets[table]=bucket.pairwise_buckets[tuple(sorted(attrs))]
            return float(self.model.get_cardinality_bound_one(statement))
        finally:self.model.table_buckets.update(saved)


class PairwiseEnsemble:
    def __init__(self,tables,domains,training,directory,config,kind):
        compatibility()
        self.kind=kind
        original_tables,original_domains=tables,domains
        self.names=Names(tables);tables,domains=self.names.data(tables,domains)
        self.parents={r[2:] for r in relationships(tables,domains)}
        if kind=='bayescard':
            sys.path.insert(0,str(ROOT/'multidataset_study/BayesCard'))
            from Schemas.graph_representation import SchemaGraph,Table
            from DataPrepare.prepare_single_tables import prepare_all_tables
            from DataPrepare.join_data_preparation import JoinDataPreparator
            from DeepDBUtils.ensemble_compilation.spn_ensemble import SPNEnsemble
            from DeepDBUtils.aqp_spn.aqp_spn import AQPSPN
            from DeepDBUtils.evaluation.utils import parse_query
            from Models.Bayescard_BN import Bayescard_BN,build_meta_info
            from Models.BN_ensemble_model import BN_ensemble
            from DeepDBUtils.ensemble_compilation.probabilistic_query import IndicatorExpectation
            from Evaluation.parse_query_imdb import generate_factors,factor_refine,prepare_single_query
            self.generate_factors,self.factor_refine,self.prepare_single_query=generate_factors,factor_refine,prepare_single_query
            self.IndicatorExpectation=IndicatorExpectation
            original=Bayescard_BN.query
            def compatible(bn,query,*args,**kwargs):
                if query=={}:return (1.,bn.nrows) if kwargs.get('return_prob',False) else bn.nrows
                return original(bn,query,*args,**kwargs)
            Bayescard_BN.query=compatible
        else:
            sys.path.insert(0,str(ROOT/'full_scale_benchmark/vendor/DeepDB'))
            from ensemble_compilation.graph_representation import SchemaGraph,Table
            from data_preparation.prepare_single_tables import prepare_all_tables
            from data_preparation.join_data_preparation import JoinDataPreparator
            from ensemble_compilation.spn_ensemble import SPNEnsemble
            from aqp_spn.aqp_spn import AQPSPN
            from evaluation.utils import parse_query
        from spn.structure.StatisticalTypes import MetaType
        self.parse_query=parse_query
        if config.get('load_state'):
            with open(config['load_state'],'rb') as stream:
                self.schema,self.planner,self.ensemble=pickle.load(stream)
            if set(self.schema.table_dictionary)==set(original_tables):
                self.names.tables={t:t for t in original_tables}
                self.names.columns={t:{c:c for c in df} for t,df in original_tables.items()}
                self.parents={r[2:] for r in relationships(original_tables,original_domains)}
            self.metrics=dict(config.get('stored_metrics',{}))
            if kind=='deepdb':self.metrics['inference_policy']='No cross-query expectation cache; per-query seed17; incoming-multiplier optimization disabled for pairwise models'
            return
        raw=directory/'raw';raw.mkdir();hdf=directory/'hdf';hdf.mkdir()
        self.schema=schema_for(tables,domains,raw,SchemaGraph,Table,header=False)
        self.parse_query=parse_query
        start=time.perf_counter()
        meta=prepare_all_tables(self.schema,str(hdf))
        prep=JoinDataPreparator(str(hdf/'meta_data.pkl'),self.schema)
        self.planner=SPNEnsemble(self.schema)
        if kind=='bayescard':self.ensemble=BN_ensemble(self.schema,bns={})
        for i,rel in enumerate(self.schema.relationships):
            df,types,nulls,size=prep.generate_n_samples(config['training_rows'],relationship_list=[rel.identifier],post_sampling_factor=10)
            model=AQPSPN([MetaType[t.name] for t in types],nulls,size,self.schema,[rel.identifier],column_names=list(df.columns),table_meta_data=meta)
            if kind=='bayescard':
                bn=Bayescard_BN(rel.identifier,build_meta_info(df.columns,nulls),size)
                import numbers
                types_bn=bn.get_attr_type(df)
                for c in df:
                    if df[c].nunique()>=len(df)/30 and isinstance(df[c].iloc[0],numbers.Number):types_bn[c]='continuous'
                bn.build_from_data(df,attr_type=types_bn,algorithm='chow-liu',max_parents=1,sample_size=200000,n_jobs=1)
                bn.init_inference_method('exact-jit');self.ensemble.bns[i]=bn
            else:
                model.learn(df.values,min_instances_slice=max(1,len(df)*.01),bloom_filters=False,rdc_threshold=.3)
            self.planner.add_spn(model)
        elapsed=time.perf_counter()-start
        path=directory/'inference_state.pkl'
        with path.open('wb') as f:pickle.dump((self.schema,self.planner,getattr(self,'ensemble',None)),f,pickle.HIGHEST_PROTOCOL)
        self.metrics=dict(preprocessing_seconds=elapsed,serialized_state_bytes=path.stat().st_size,
                          state_size_kind='ensemble plus planner metadata',intermediate_storage='whole-frame pickle replaces HDF5; values unchanged',config=f'Adapted pairwise ensemble; training_rows={config["training_rows"]}; no RDC ensemble selection')
        if kind=='deepdb':self.metrics['inference_policy']='No cross-query expectation cache; per-query seed17; incoming-multiplier optimization disabled for pairwise models'
    def estimate(self,query):
        q=self.parse_query(legacy_sql(self.names.query(query),self.parents),self.schema)
        if self.kind=='deepdb':
            # Do not time cached predicate answers. Keep the upstream ten-start
            # policy reproducible independently of earlier optimizer calls.
            import random
            self.planner.cached_expecation_vals.clear()
            saved=random.getstate();random.seed(17)
            try:
                value=self.planner.cardinality(q,rdc_spn_selection=False,
                                               exploit_incoming_multipliers=False)
                return float(value[2])
            finally:random.setstate(saved)
        first,rels,tabs=self.planner._greedily_select_first_cardinality_spn(q,rdc_spn_selection=False)
        factors=self.factor_refine(self.generate_factors(self.planner,q,first,rels,tabs,rdc_spn_selection=False,merge_indicator_exp=True,exploit_incoming_multipliers=True,prefer_disjunct=False))
        parsed=[]
        for f in factors:
            if isinstance(f,self.IndicatorExpectation):
                ranges=f.spn._parse_conditions(f.conditions);condition,fanout=self.prepare_single_query(ranges,f)
                parsed.append(dict(bn_index=self.planner.spns.index(f.spn),inverse=f.inverse,query=condition,expectation=fanout))
            elif isinstance(f,(float,int,np.number)):parsed.append(f)
            else:raise NotImplementedError(type(f))
        decoded=self.ensemble.parse_query_all([parsed])[0]
        if any(f['query'] is None and not f['inverse'] for f in decoded[1:]):return 1.
        return float(self.ensemble.cardinality(decoded))
