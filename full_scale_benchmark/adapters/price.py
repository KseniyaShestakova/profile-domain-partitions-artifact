"""Published PRICE checkpoint with freshly generated statistics and PG features.

All adaptation is schema/feature preparation. SQL features and neural inference
use the authors' implementation. No target-query labels enter the model.
"""
import tempfile
import math
import os
import pickle
import re
import sys
import time
import numpy as np
from common import ROOT, sql


class Estimator:
    def __init__(self,tables,domains,training,directory,config):
        from adapters.learned import Names
        self.names=Names(tables);tables,domains=self.names.data(tables,domains)
        import torch
        import psycopg2
        self.torch=torch;torch.set_num_threads(1)
        repo=ROOT/'full_scale_benchmark/vendor/PRICE'
        sys.path.insert(0,str(repo));sys.path.insert(0,str(repo/'setup'))
        from features_tool import Sql2Feature
        from model.encoder import RegressionModel
        from utils.model.padding import features_padding
        self.padding=features_padding
        self.pg=psycopg2.connect(os.environ.get('CARDEST_PRICE_PG_DSN','dbname=postgres host=/tmp port=55432'))
        self.pg.autocommit=True
        self.schema='ce_'+directory.parent.name.replace('.','_')+'_'+directory.parent.parent.name.replace('.','_')
        with self.pg.cursor() as cur:
            cur.execute('CREATE SCHEMA "'+self.schema+'"')
            cur.execute('SET search_path TO "'+self.schema+'"');cur.execute('SET max_parallel_workers_per_gather=0')
            cur.execute("SET statement_timeout='30s'")
            for t,df in tables.items():
                columns=', '.join('"'+c.lower()+'" DOUBLE PRECISION' for c in df)
                cur.execute('CREATE TABLE "'+t.lower()+'" ('+columns+')')
                buffer=tempfile.TemporaryFile(mode='w+',encoding='utf-8');df.to_csv(buffer,index=False,header=False,na_rep='\\N');buffer.seek(0)
                cur.copy_expert('COPY "'+t.lower()+'" FROM STDIN WITH (FORMAT CSV, NULL \'\\N\')',buffer)
                buffer.close()
        tick=time.perf_counter()
        with self.pg.cursor() as cur:cur.execute('ANALYZE')
        self.alias={t:'t'+str(i) for i,t in enumerate(tables)}
        f=Sql2Feature.__new__(Sql2Feature);f.database=self.schema;f.bin_size=40;f.usage='test'
        f.columns_distributions={};f.columns_bin_edges={};f.columns_summary={}
        f.information_histogram={};f.information_summary={};f.information_size={};f.information_fanout={}
        f.information_coltype={'abbrev':self.alias,'col_type':{}}
        for t,df in tables.items():
            alias=self.alias[t];f.information_histogram[alias]={};f.information_summary[alias]={}
            f.information_size[alias]={'size':len(df)};types={'ctn':[],'dsct':[]}
            for c in df:
                values=df[c].dropna().to_numpy(dtype=float);hist,edges=np.histogram(values,bins=40)
                f.information_histogram[alias][c.lower()]=dict(hist=hist.astype(float),bin_edges=edges,len=len(df),min_value=float(values.min()) if len(values) else 0,max_value=float(values.max()) if len(values) else 0)
                # Upstream requires schema-provided categorical/continuous labels.
                # Fixed data-only policy: <=40 distinct numeric values => categorical.
                counts=df[c].value_counts(sort=False)
                category='dsct' if len(counts)<=40 else 'ctn';types[category].append(c.lower())
                if category=='dsct':f.information_summary[alias][c.lower()]=dict(keys=counts.index.tolist(),values=counts.tolist())
            f.information_coltype['col_type'][alias]=types
        for roles in domains.values():
            for a in range(len(roles)):
                for b in range(a+1,len(roles)):
                    t,c=roles[a];u,d=roles[b];fanouts=[]
                    for left,col,right,key in ((t,c,u,d),(u,d,t,c)):
                        vals=tables[left][col].to_numpy();valid=np.isfinite(vals);vals=vals[valid]
                        counts=tables[right][key].value_counts()
                        matched=counts.reindex(vals,fill_value=0).to_numpy(dtype=float)
                        edges=f.information_histogram[self.alias[left]][col.lower()]['bin_edges']
                        index=np.minimum(np.searchsorted(edges,vals,side='right')-1,39)
                        den=np.bincount(index,minlength=40);num=np.bincount(index,weights=matched,minlength=40)
                        fanouts.append(np.divide(num,den,out=np.zeros(40),where=den>0).tolist())
                    x=self.alias[t]+'.'+c.lower();y=self.alias[u]+'.'+d.lower()
                    f.information_fanout[x,y]=fanouts;f.information_fanout[y,x]=fanouts[::-1]
        self.features=f
        checkpoint=repo/'results/model_params.pth'
        self.model=RegressionModel(1,2,2,1,40,4,43,512,1024,1,256,6,8,.2)
        weights=torch.load(checkpoint,map_location='cpu')
        self.model.load_state_dict({k.removeprefix('module.'):v for k,v in weights.items()});self.model.eval()
        elapsed=time.perf_counter()-tick
        stats=directory/'price_statistics.pkl'
        with stats.open('wb') as stream:pickle.dump(f.__dict__,stream,pickle.HIGHEST_PROTOCOL)
        with self.pg.cursor() as cur:
            cur.execute('SELECT * FROM pg_stats WHERE schemaname=%s',(self.schema,));pg_stats=cur.fetchall()
        pgfile=directory/'postgres_statistics.pkl'
        with pgfile.open('wb') as stream:pickle.dump(pg_stats,stream,pickle.HIGHEST_PROTOCOL)
        self.metrics=dict(preprocessing_seconds=elapsed,serialized_state_bytes=stats.stat().st_size+checkpoint.stat().st_size+pgfile.stat().st_size,
                          pretrained_weights_bytes=checkpoint.stat().st_size,state_size_kind='PRICE statistics + shared checkpoint + pg_stats export; PostgreSQL runtime/catalog overhead not isolated',
                          config='published pretrained CPU checkpoint, 40 bins, no finetuning; <=40 distinct values categorical; single-table subplans use PostgreSQL',
                          pretrained_training_seconds=None,pretraining_note='published checkpoint; pretraining cost is not included or claimed zero')
    def estimate(self,query):
        query=self.names.query(query)
        for table,_,_,predicates in query[0]:
            for column,op,value in predicates:
                hist=self.features.information_histogram[self.alias[table]][column]
                low,high=hist['min_value'],hist['max_value']
                empty=(op is np.equal and not low<=value<=high or
                       op is np.less and value<=low or op is np.less_equal and value<low or
                       op is np.greater and value>=high or op is np.greater_equal and value>high or
                       op is np.not_equal and low==high==value)
                if empty:return 0.
                category=self.features.information_summary[self.alias[table]].get(column)
                if op is np.equal and category is not None and value not in category['keys']:return 0.
        statement=sql(query).replace('"','').lower()
        for i,(table,_,_,_) in enumerate(query[0]):
            statement=re.sub(r'\ba'+str(i)+r'\b',self.alias[table],statement)
        with self.pg.cursor() as cur:
            cur.execute('EXPLAIN (FORMAT JSON) '+statement)
            plan=cur.fetchone()[0][0]['Plan']
        while plan.get('Node Type') in ('Aggregate','Gather','Finalize Aggregate'):
            plan=plan['Plans'][0]
        pg_estimate=float(plan['Plan Rows'])
        if len(query[0])==1:return pg_estimate
        if any(op is np.not_equal for _,_,_,preds in query[0] for _,op,_ in preds):raise NotImplementedError('PRICE feature code does not implement != predicates')
        features=self.features.create_sql_features(statement)
        if features is None:raise NotImplementedError('PRICE requires a supported acyclic equijoin feature graph')
        data,nj,nf,nt,nc=features
        if nc==0:data=(*data[:3],self.torch.empty(0))
        inputs,masks=self.padding(40,4,43,[data],[nj],[nf],[nt],[nc])
        for obj in (self.model,self.model.scale_embedding,self.model.filter_embedding):
            obj.n_join_col=nj;obj.n_fanout=nf;obj.n_table=nt;obj.n_filter_col=nc
        torch=self.torch
        with torch.no_grad():
            prediction=self.model(inputs[0].float().unsqueeze(0),torch.tensor([[math.log(pg_estimate+1)+1]]),masks[0].unsqueeze(0),*[torch.tensor([[float(v)]]) for v in (nj,nf,nt,nc)]).item()
        return max(0.,math.exp(prediction-1)-1)
    def close(self):self.pg.close()
