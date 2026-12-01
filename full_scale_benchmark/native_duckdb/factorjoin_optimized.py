"""Paper optimizations on the common schemas; preparation is a separate process."""
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import sys
import time
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parents[2]
HERE=ROOT/'full_scale_benchmark'
sys.path[:0]=[str(HERE),str(HERE/'reproduction')]


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def install_training_compatibility():
    """Keep GBSA bytecode; adapt uniform budget mappings and trivial unique groups."""
    pins=json.loads((HERE/'sources.json').read_text())['FactorJoin']
    sys.path[:0]=[str(ROOT/pins['path']),str(HERE/'reproduction/deps_factorjoin')]
    import Join_scheme.data_prepare as dp
    from Join_scheme.binning import greedy_bucketize,naive_bucketize
    log=[]
    def greedy(data,sample_rate,n_bins=100,primary_keys=(),return_data=True):
        if isinstance(n_bins,dict):
            budgets=set(n_bins.values())
            if len(budgets)!=1:raise ValueError('Only uniform per-group GBSA budget transport supported')
            n_bins=next(iter(budgets))
        # The public GBSA routine indexes its first non-PK unconditionally.
        # When every participating key is unique, frequency variance is zero
        # and greedy refinement has no applicable work. Use its original
        # bucket constructor, preserving exact values and frequency statistics.
        if all(k in primary_keys for k in data):
            import numpy as np
            if not all(len(np.unique(values))==len(values) for values in data.values()):
                raise NotImplementedError('Upstream GBSA has no non-PK start key, but the heuristic PK group is not exactly unique; no silent replacement')
            log.append(dict(keys=sorted(data),reason='all keys classified primary by upstream; zero frequency variance; GBSA has no non-PK start key',implementation='original naive_bucketize for this degenerate group only'))
            return naive_bucketize(data,sample_rate,n_bins,list(primary_keys),return_data)
        return greedy_bucketize(data,sample_rate,n_bins,list(primary_keys),return_data)
    dp.greedy_bucketize=greedy
    return dp,log


def prepare(dataset,directory):
    from common import full
    import random
    import numpy as np
    random.seed(0);np.random.seed(0)
    from native_duckdb.run_matrix import save
    directory.mkdir(parents=True,exist_ok=False)
    tick=time.perf_counter()
    if dataset=='stats':
        source=HERE/'results/factorjoin_paper_pipeline_20261125/stats/artifact'
        model=source/'models/model_stats_greedy_100.pkl'
        save(directory/'state.json',dict(dataset=dataset,kind='stats100',artifact=str(source),model_sha256=sha(model)))
        metrics=dict(preparation='Reuse immutable original greedy100 Chow-Liu BN; online inference rerun',model_sha256=sha(model))
    else:
        tables,domains,queries,compiled,*_=full.bench.study.load(dataset)
        dp,exceptions=install_training_compatibility()
        if dataset=='financial':
            from original_transfer import FactorJoin
            os.environ['ORIGINAL_FACTORJOIN_BUCKET']='greedy'
            os.environ['ORIGINAL_FACTORJOIN_BINS']='100'
            # Constructor expects a fresh directory with no source/models subdirs.
            base=FactorJoin(tables,domains,[],directory,dict(seed=0))
            metrics=dict(base.metrics,gbsa_degenerate_groups=exceptions)
            saved=[*list((directory/'models').glob('*.pkl')),directory/'transport.json']
            if (directory/'pair_bucket_views.pkl').exists():saved.append(directory/'pair_bucket_views.pkl')
            save(directory/'state.json',dict(dataset=dataset,kind='financial100',artifact=str(directory),
                artifact_hashes={str(p.relative_to(directory)):sha(p) for p in saved}))
        else:
            from factorjoin_job_sampling import JobSampling
            from Evaluation import training
            from Sampling import create_binned_cols as sampling
            original_train=training.train_one_imdb
            def train(*args,**kwargs):
                kwargs['bucket_method']='greedy'
                return original_train(*args,**kwargs)
            training.train_one_imdb=train
            historical=HERE/'results/factorjoin_paper_pipeline_20261125/imdb_full'
            old=json.loads((historical/'result.json').read_text())
            old_schema=old['metrics']['postgres_schema']
            original_create=sampling.create_binned_cols
            checks=[]
            def create_fixed(dsn,bins,equivalent,percentage,kind):
                import psycopg2
                from psycopg2 import sql
                con=psycopg2.connect(dsn);con.autocommit=True
                # Precreate the new sample tables with the SAME row population.
                # The original CREATE IF NOT EXISTS then retains those rows;
                # its original bin-column construction runs unchanged.
                with con.cursor() as cur:
                    for table,frame in tables.items():
                        columns=sql.SQL(',').join(map(sql.Identifier,frame.columns))
                        sample=table+'_ss1d0'
                        cur.execute(sql.SQL('CREATE TABLE {} AS SELECT {} FROM {}.{}').format(
                            sql.Identifier(sample),columns,sql.Identifier(old_schema),sql.Identifier(sample)))
                original_create(dsn,bins,equivalent,percentage,kind)
                with con.cursor() as cur:
                    for table,frame in tables.items():
                        columns=sql.SQL(',').join(map(sql.Identifier,frame.columns));sample=table+'_ss1d0'
                        one=sql.SQL('SELECT {} FROM {}').format(columns,sql.Identifier(sample))
                        two=sql.SQL('SELECT {} FROM {}.{}').format(columns,sql.Identifier(old_schema),sql.Identifier(sample))
                        cur.execute(sql.SQL('SELECT COUNT(*) FROM (({} EXCEPT ALL {}) UNION ALL ({} EXCEPT ALL {})) delta').format(one,two,two,one))
                        different=cur.fetchone()[0]
                        if different:raise AssertionError(('Sample populations differ',table,different))
                        checks.append(dict(table=table,identical_payload_multiset=True,source_schema=old_schema))
                con.close()
            sampling.create_binned_cols=create_fixed
            base=JobSampling(tables,domains,directory,bins=100,
                pg_reference=HERE/'results/postgres_native_fixed_20261125/imdb_full/postgres/result.json')
            metrics=dict(base.metrics,config='Original GBSA greedy100, n_dim_dist=1; fixed historical 1% sample population, native progressive batch',
                         sample_population_checks=checks,gbsa_degenerate_groups=exceptions,
                         preprocessing_policy='New GBSA model and rebinned copies of unchanged historical sample rows; no resampling')
            metrics['bin_setting']='Uniform requested 100-bin GBSA budget; actual bins recorded separately'
            # JobSampling.reload verifies this exported source before inference.
            files={str(p.relative_to(directory/'source')):sha(p) for p in (directory/'source').rglob('*.py')}
            save(directory/'source_provenance.json',dict(files=files))
            save(directory/'state.json',dict(dataset=dataset,kind='job_greedy100',artifact=str(directory)))
            base.close()
    metrics.update(optimized_preparation_seconds=time.perf_counter()-tick,
                   optimizations=['100-bin budget','greedy bin selection where nontrivial','Chow-Liu one/two-dimensional factors for BN datasets; one-dimensional sampling factors for JOB','query-local conditional and intermediate-factor reuse'],
                   inapplicable=['incremental updates: static data','workload-based bin-budget allocation: no workload-tuned budget specified'])
    save(directory/'result.json',dict(status='prepared',dataset=dataset,metrics=metrics))


class OptimizedBN:
    def __init__(self,base):
        self.base=base
        self.metrics=dict(base.metrics,inference_policy='Query-local BN and intermediate elimination-factor reuse plus parser reuse; original 2D bound formulas')
    def __getattr__(self,name):return getattr(self.base,name)
    def estimate(self,query):return self.base.estimate(query)
    def estimate_subplans(self,query,masks):
        from common import subset
        from factorjoin_progressive import Reuse,replace,clone
        tick=time.perf_counter();session=Reuse(self.base.model)
        cache={};parsing=dict(parser_computations=0,parser_reuses=0)
        original=self.base.model.parse_query_simple
        def parse(statement):
            if statement not in cache:
                cache[statement]=clone(original(statement));parsing['parser_computations']+=1
            else:parsing['parser_reuses']+=1
            return clone(cache[statement])
        values={}
        try:
            with replace(self.base.model,'parse_query_simple',parse),session.active():
                for mask in masks:values[mask]=float(self.base.estimate(subset(query,mask)))
        finally:
            self.last_subplan_trace=dict(session.stats,**parsing,seconds=time.perf_counter()-tick,
                estimates={str(m):v for m,v in values.items()},cache_scope='one query and one repetition; discarded on success/failure')
        return values


def load(dataset,artifact,tables,domains,training,directory,config):
    if dataset=='stats':
        from factorjoin_stats import OriginalFactorJoin
        state=json.loads((artifact/'state.json').read_text())
        base=OriginalFactorJoin(tables,domains,training,directory,config,artifact=Path(state['artifact']),
                                model_name='model_stats_greedy_100.pkl',implementation='Original STATS GBSA100 Chow-Liu BN with query-local progressive reuse')
        if sha(Path(state['artifact'])/'models/model_stats_greedy_100.pkl')!=state['model_sha256']:
            raise AssertionError('Saved STATS model changed')
        return OptimizedBN(base)
    if dataset=='financial':
        from native_duckdb.saved_estimators import primary_model
        state=json.loads((artifact/'state.json').read_text())
        for name,digest in state['artifact_hashes'].items():
            if sha(artifact/name)!=digest:raise AssertionError(('Financial model changed',name))
        provenance=json.loads((artifact/'source_provenance.json').read_text())
        for name,digest in provenance['files'].items():
            if sha(artifact/'source'/name)!=digest:raise AssertionError(('Upstream source changed',name))
        base=primary_model('factorjoin',dataset,artifact,(tables,domains,training,directory,config))
        return OptimizedBN(base)
    from factorjoin_job_sampling import JobSampling
    base=JobSampling.reload(artifact,directory)
    return base


def validate(dataset,artifact,directory):
    """Compare every connected subset, outside reported benchmark timings."""
    from common import full,subset
    from optimizer import connected
    from native_duckdb.run_matrix import save
    tables,domains,queries,compiled,*_=full.bench.study.load(dataset)
    directory.mkdir(parents=True,exist_ok=False)
    base=load(dataset,artifact,tables,domains,[],directory,dict(dataset=dataset))
    rows=[]
    for i,query in enumerate(compiled):
        if hasattr(base,'set_query_sql'):base.set_query_sql(queries[i]['sql'],len(query[0]))
        masks=sorted((m for m in range(1,1<<len(query[0])) if connected(query,m)),key=lambda m:(bin(m).count('1'),m))
        try:
            values=base.estimate_subplans(query,masks)
            expected=(base.audit_native_batch(query,masks) if dataset=='imdb_full' else
                      {m:base.base.estimate(subset(query,m)) for m in masks})
            for mask in masks:
                x,y=values[mask],expected[mask]
                if not (math.isfinite(x) and math.isfinite(y)):
                    if math.isnan(x) and math.isnan(y):continue
                    raise AssertionError(('Nonfinite mismatch',mask,x,y))
                if x<0 or not math.isclose(x,y,rel_tol=1e-10,abs_tol=1e-7):
                    raise AssertionError(('Changed bound',mask,x,y))
            rows.append(dict(index=i,status='matched',subplans=len(masks),nonfinite_masks=[m for m in masks if not math.isfinite(values[m])]))
        except Exception:
            import traceback
            rows.append(dict(index=i,status='failed',error=traceback.format_exc()))
        save(directory/'validation.json',dict(dataset=dataset,status='running',rows=rows))
    status='passed' if all(r['status']=='matched' for r in rows) else 'failed'
    save(directory/'validation.json',dict(dataset=dataset,status=status,rows=rows,
        contract='BN: original same-model isolated subplan API; sampling: original identical full-query/prefix batch context; paired NaNs retained as numerical failures'))
    if hasattr(base,'close'):base.close()
    if status!='passed':raise AssertionError('Optimized estimator parity validation failed')
