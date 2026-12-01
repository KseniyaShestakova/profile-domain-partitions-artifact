"""Original JOB sampling/1D progressive pipeline on the JOB-light schema.

Upstream files are exported unchanged. Supplied schema/CSV transport, isolated
PostgreSQL views and connection seed setup are adapter responsibilities. Query
histograms are recomputed for every online call; the original file-loader and
get_cardinality_bound_all run unmodified. No BN or 2D reuse adapter is used.
"""
import copy
import hashlib
import json
from pathlib import Path
import pickle
import time
from types import SimpleNamespace

import numpy as np
from common import ROOT
from factorjoin_stats import original_sql


def install_sqlparse_compatibility():
    """Restore token-container interfaces expected by the original JOB parser.

    sqlparse 0.5 no longer exposes len(TokenList); the authors wrap a Where
    token in TokenList and its iterator consequently needs that interface.
    The singleton Identifier iterator extends the same parser transport to
    optimizer singleton subqueries. No tokens, predicates or estimates change.
    """
    import sqlparse
    applied=[]
    if not hasattr(sqlparse.sql.TokenList,'__len__'):
        sqlparse.sql.TokenList.__len__=lambda self:len(self.tokens)
        applied.append('TokenList.__len__ delegates to its contained tokens')
    if not hasattr(sqlparse.sql.Identifier,'get_identifiers'):
        sqlparse.sql.Identifier.get_identifiers=lambda self:iter((self,))
        applied.append('Singleton Identifier.get_identifiers yields the identifier')
    return dict(version=sqlparse.__version__,compatibility=applied)


def progressive_pairs(query,masks):
    """Stable alias names and a connected, already available right-hand prefix."""
    from optimizer import connected
    pairs=[];joined=[]
    for mask in masks:
        if mask & (mask-1)==0: continue
        members=[i for i in range(len(query[0])) if mask & (1<<i)]
        # original_sql anchors each equality group at its first alias. Build
        # forwards from that anchor: adding it last can make the legacy native
        # routine count the same right-hand group once per redundant star edge.
        left=next(i for i in reversed(members) if connected(query,mask ^ (1<<i)))
        right=' '.join(chr(97+i) for i in members if i!=left)
        pairs.append((chr(97+left),right));joined.append(mask)
    return pairs,joined


class JobSampling:
    @classmethod
    def reload(cls,artifact,directory,dsn='dbname=postgres host=/tmp port=55432'):
        """Reuse immutable trained bins and fixed samples after an adapter fix."""
        import sys
        import psycopg2
        compatibility=install_sqlparse_compatibility()
        reference=artifact/'result.json';prior=json.loads(reference.read_text())
        provenance=json.loads((artifact/'source_provenance.json').read_text())
        for name,sha in provenance['files'].items():
            assert hashlib.sha256((artifact/'source'/name).read_bytes()).hexdigest()==sha
        sys.path.insert(0,str(artifact/'source'))
        import Join_scheme.data_prepare
        obj=cls.__new__(cls)
        obj.model=pickle.loads(Path(prior['metrics']['model_path']).read_bytes())
        assert hashlib.sha256(Path(prior['metrics']['model_path']).read_bytes()).hexdigest()==prior['metrics']['model_sha256']
        obj.directory=directory;obj.histograms=directory/'online_histograms';obj.histograms.mkdir()
        obj.model.SPERCENTAGE=1.0;obj.model.query_sample_location=str(obj.histograms)
        schema=prior['metrics']['postgres_schema']
        obj.dsn=dsn+" options='-c search_path="+schema+",pg_catalog'"
        obj.pg=psycopg2.connect(obj.dsn);obj.pg.autocommit=True
        from psycopg2 import sql as pgsql
        with obj.pg.cursor() as cur:
            for table,expected in prior['metrics']['sample_populations'].items():
                column=expected['fingerprint_column']
                cur.execute(pgsql.SQL('SELECT COUNT(*), COALESCE(SUM({k}),0), COALESCE(SUM({k}::numeric*{k}),0) FROM {t}').format(k=pgsql.Identifier(column),t=pgsql.Identifier(table+'_ss1d0')))
                n,total,squares=cur.fetchone()
                assert (n,str(total),str(squares))==(expected['rows'],expected['key_sum'],expected['key_squared_sum']),('Sample table changed',table)
        obj.metrics=dict(prior['metrics'],reloaded_artifact=str(artifact),reloaded_result_sha256=hashlib.sha256(reference.read_bytes()).hexdigest(),
            parser_dependency_compatibility=compatibility,
            native_prefix_policy='Add later aliases to an earlier connected prefix, retaining original_sql equality anchors',
            preprocessing_policy='Attributed to original sampling-model/sample-table construction; no retraining or resampling')
        obj.last_details={};obj.current_name='query.pkl'
        return obj

    def __init__(self,tables,domains,directory,bins=100,dsn='dbname=postgres host=/tmp port=55432',pg_reference=None):
        parser_compatibility=install_sqlparse_compatibility()
        import psycopg2
        from psycopg2 import sql as pgsql
        from original_transfer import export_source
        source=export_source('factorjoin',directory)
        import Join_scheme.data_prepare as dp
        from Schemas.graph_representation import SchemaGraph,Table
        from adapters.learned import relationships
        from Evaluation.training import train_one_imdb
        from Sampling import create_binned_cols as prepare
        start=time.perf_counter()
        raw=directory/'data';raw.mkdir();models=directory/'models';models.mkdir()
        schema=SchemaGraph()
        for table,frame in tables.items():
            file=raw/(table+'.csv');frame.to_csv(file,index=False,header=False)
            schema.add_table(Table(table,attributes=list(frame.columns),table_size=len(frame),csv_file_location=str(file)))
        for relation in relationships(tables,domains): schema.add_relationship(*relation)
        # All original statistics and training routines remain unchanged; only
        # the unused full-JOB schema is replaced by the supplied JOB-light one.
        dp.gen_imdb_schema=lambda _:schema
        _,equivalent=dp.identify_key_values(schema)
        train_one_imdb(str(raw/'{}.csv'),str(models),n_dim_dist=1,
            bin_size={key:bins for key in equivalent},bucket_method='fixed_start_key',
            sample_size=1000000,save_bucket_bins=True,seed=0)
        self.model=pickle.loads((models/'model_imdb_costumized.pkl').read_bytes())
        buckets=pickle.loads((models/'imdb_buckets.pkl').read_bytes())
        self.directory=directory
        self.histograms=directory/'online_histograms';self.histograms.mkdir()
        self.model.SPERCENTAGE=1.0
        self.model.query_sample_location=str(self.histograms)
        self.pg=psycopg2.connect(dsn);self.pg.autocommit=True
        schema_name='fj_job_'+hashlib.sha256(str(directory.resolve()).encode()).hexdigest()[:16]
        reference=json.loads(Path(pg_reference).read_text())
        base_schema=reference['metrics']['schema']
        with self.pg.cursor() as cur:
            cur.execute(pgsql.SQL('CREATE SCHEMA {}').format(pgsql.Identifier(schema_name)))
            cur.execute(pgsql.SQL('SET search_path TO {}, pg_catalog').format(pgsql.Identifier(schema_name)))
            for table,frame in tables.items():
                # Existing canonical tables are read-only. New samples and bin
                # columns are confined to this new, isolated schema.
                cur.execute(pgsql.SQL('CREATE VIEW {} AS SELECT * FROM {}.{}').format(
                    pgsql.Identifier(table),pgsql.Identifier(base_schema),pgsql.Identifier(table)))
                cur.execute(pgsql.SQL('SELECT COUNT(*) FROM {}').format(pgsql.Identifier(table)))
                assert cur.fetchone()[0]==len(frame)
            cur.execute('SELECT version()');version=cur.fetchone()[0]
        options='-c search_path='+schema_name+',pg_catalog'
        self.dsn=dsn+" options='"+options+"'"
        original_pg=prepare.pg
        def seeded_connect(*args,**kwargs):
            con=psycopg2.connect(*args,**kwargs)
            with con.cursor() as cur: cur.execute('SELECT setseed(0.17)')
            return con
        prepare.pg=SimpleNamespace(connect=seeded_connect)
        try:
            prepare.create_binned_cols(self.dsn,copy.deepcopy(buckets),equivalent,1.0,'ss')
        finally: prepare.pg=original_pg
        sample_info={}
        with self.pg.cursor() as cur:
            for table in tables:
                sample=table+'_ss1d0'
                column=self.model.table_buckets[table].id_attributes[0].split('.')[-1]
                cur.execute(pgsql.SQL('ANALYZE {}').format(pgsql.Identifier(sample)))
                cur.execute(pgsql.SQL('SELECT COUNT(*), COALESCE(SUM({k}),0), COALESCE(SUM({k}::numeric*{k}),0) FROM {t}').format(k=pgsql.Identifier(column),t=pgsql.Identifier(sample)))
                n,total,squares=cur.fetchone()
                sample_info[table]=dict(rows=n,fingerprint_column=column,key_sum=str(total),key_squared_sum=str(squares))
        self.metrics=dict(preprocessing_seconds=time.perf_counter()-start,
            implementation='Original JOB train_one_imdb, create_binned_cols, get_binned_sqls, load_sample_imdb_one_query and get_cardinality_bound_all; supplied six-table JOB-light schema',
            config=f'fixed_start_key, {bins} bins per key group, n_dim_dist=1, Bernoulli 1%, training-key sample cap 1m, training seed0, PostgreSQL sampling setseed(0.17)',
            requested_bins_per_group=bins,actual_bins_per_group={key:len(bucket.bins) for key,bucket in buckets.items()},
            bin_setting='100 follows paper main text; released JOB default is title.id=800',
            postgres_version=version,postgres_schema=schema_name,source_pg_schema=base_schema,
            pg_source_result=str(pg_reference),sample_populations=sample_info,
            source=str(source),model_path=str(models/'model_imdb_costumized.pkl'),
            model_sha256=hashlib.sha256((models/'model_imdb_costumized.pkl').read_bytes()).hexdigest(),
            timing_scope='Online: fresh sample filtering/group-by and query-histogram file transport plus unchanged native progressive inference. Prepared-query inference reported separately.',
            sample_policy='Original <1000-row full-sample rule and original empty-sample fallback retained',
            parser_dependency_compatibility=parser_compatibility,
            state_size_kind='Model plus database sample tables; isolated sample storage reported separately')
        with self.pg.cursor() as cur:
            cur.execute('SELECT SUM(pg_total_relation_size(c.oid)) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relkind=%s',(schema_name,'r'))
            self.metrics['sample_database_bytes']=int(cur.fetchone()[0] or 0)
        self.metrics['serialized_state_bytes']=(models/'model_imdb_costumized.pkl').stat().st_size+self.metrics['sample_database_bytes']
        self.last_details={}
        self.current_name='query.pkl'

    def set_query_sql(self,statement,size):
        # Original SQL transport is rebuilt with stable letter aliases, required
        # by the upstream JOB sampling parser. No prediction is retained here.
        self.current_name='query_'+hashlib.sha256(statement.encode()).hexdigest()[:16]+'.pkl'

    def prepare(self,query):
        from Sampling.get_query_binned_cards import get_binned_sqls
        statement=original_sql(query)
        start=time.perf_counter()
        aliases,columns,queries=get_binned_sqls(statement,self.model.equivalent_keys,1.0)
        results=[]
        for query_sql,no_filter in queries:
            tick=time.perf_counter()
            if no_filter: rows=None
            else:
                with self.pg.cursor() as cur:
                    cur.execute(query_sql);rows=cur.fetchall()
            results.append((rows,time.perf_counter()-tick))
        data=dict(all_aliases=aliases,all_columns=columns,all_sqls=queries,results=results)
        with (self.histograms/self.current_name).open('wb') as f: pickle.dump(data,f,pickle.HIGHEST_PROTOCOL)
        return statement,time.perf_counter()-start,data

    def infer(self,query,masks,statement):
        from Sampling.load_sample import load_sample_imdb_one_query
        aliases,_,_,join_keys=self.model.parse_query_simple(statement)
        factors=load_sample_imdb_one_query(self.model.table_buckets,aliases,self.current_name,join_keys,
            self.model.ground_truth_factors_no_filter,1.0,str(self.histograms))
        pairs,joined=progressive_pairs(query,masks)
        values={1<<i:float(factors[chr(97+i)].table_len) for i in range(len(query[0])) if (1<<i) in masks}
        if pairs:
            bounds=self.model.get_cardinality_bound_all(statement,pairs,self.current_name)
            values.update(zip(joined,map(float,bounds)))
        return values,pairs

    def evaluate(self,query,masks):
        statement,sampling,data=self.prepare(query)
        start=time.perf_counter();values,pairs=self.infer(query,masks,statement)
        inference=time.perf_counter()-start
        self.last_details=dict(sample_histogram_seconds=sampling,prepared_inference_seconds=inference,
            sample_misses=sum(cards is not None and sum(n for _,n in cards)==0 for cards,_ in data['results']),
            native_progressive_pairs=pairs,query_histogram=self.current_name)
        return values

    def estimate(self,query):
        from optimizer import connected
        if len(query[0])==1 and not query[0][0][3]:
            self.last_details=dict(sample_histogram_seconds=0.,prepared_inference_seconds=0.,sample_misses=0,
                native_progressive_pairs=[],query_histogram=None)
            return float(self.model.ground_truth_factors_no_filter[query[0][0][0]].table_len)
        full=(1<<len(query[0]))-1
        # Native progressive inference requires predecessor factors even when
        # only the full-query estimate is requested.
        chain=[];mask=full
        while mask & (mask-1):
            chain.append(mask)
            left=next(i for i in reversed(range(len(query[0]))) if mask & (1<<i) and connected(query,mask ^ (1<<i)))
            mask ^= 1<<left
        chain.append(mask)
        values=self.evaluate(query,list(reversed(chain)))
        return values[full]

    def estimate_subplans(self,query,masks):
        start=time.perf_counter();values=self.evaluate(query,masks)
        self.last_subplan_trace=dict(self.last_details,seconds=time.perf_counter()-start,
            estimates={str(m):v for m,v in values.items()},cache_scope='native query-local progressive factors; fresh sample filtering every call')
        return values

    def audit_native_batch(self,query,masks):
        """Replay the public original API in its same full-query context.

        Isolated SQL queries can produce different approximate bounds: their
        equality graph/anchor changes when the full query's anchor is absent.
        The reference for the progressive adapter is the authors' full-query
        API with the exact same ordered prefix requests, not isolated queries.
        """
        from Sampling.load_sample import load_sample_imdb_one_query
        statement,_,_=self.prepare(query)
        aliases,_,_,keys=self.model.parse_query_simple(statement)
        factors=load_sample_imdb_one_query(self.model.table_buckets,aliases,self.current_name,keys,
            self.model.ground_truth_factors_no_filter,1.0,str(self.histograms))
        values={1<<i:float(factors[chr(97+i)].table_len) for i in range(len(query[0])) if (1<<i) in masks}
        joined=[m for m in masks if m & (m-1)]
        pairs=[]
        for mask in joined:
            members=[i for i in range(len(query[0])) if mask & (1<<i)]
            pairs.append((chr(97+members[-1]),' '.join(chr(97+i) for i in members[:-1])))
        values.update(zip(joined,map(float,self.model.get_cardinality_bound_all(statement,pairs,self.current_name))))
        return values

    def close(self): self.pg.close()
