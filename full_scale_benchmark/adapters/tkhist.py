"""Supplied-schema transport into pinned, unmodified TKHist histogram operators.

The upstream two-path formula divides by the literal 91976 (STATS posts).
We supply the bridge table cardinality as schema metadata for other datasets.
"""
import sys
import time
import logging
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd

UPSTREAM = Path(__file__).resolve().parents[1] / 'vendor/TKHist'
COMMIT = 'db211d21b252d163cabeb8aea65cb3380969a093'


@lru_cache(maxsize=1)
def imports():
    # Upstream logger opens a relative logs/ file at import time.
    Path('logs').mkdir(exist_ok=True)
    sys.path.insert(0, str(UPSTREAM))
    from joins.table_top_k import TableContainerTopK, KeyColumnTopK, NonKeyColumnTopK
    from joins.engine_topk import single_table_query, multi_query_with_same_column
    from joins.domain import Domain, SingleTablePushedDownCondition
    from joins.histograms.histograms import get_dominating_items_in_histograms
    logging.getLogger().setLevel(logging.WARNING)
    return locals()


def save_json(path,value):
    import json
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
    temporary.replace(path)


class Estimator:
    def __init__(self, tables, domains, queries, grid=200, topk=10, dataset=None):
        api=imports(); tick=time.perf_counter()
        self.models={'method':'topk','schema':SimpleNamespace(categoricals={})}
        self.failures={}; self.grid=grid; self.topk=topk
        args=SimpleNamespace(method='topk', grid=grid, topk=topk, cdf=False)
        relevant={t:sorted({c for q in queries for name,_,_,ps in q[0] if name==t for c,_,_ in ps}) for t in tables}
        bins={}
        for domain,roles in domains.items():
            lo=min(tables[t][c].min() for t,c in roles); hi=max(tables[t][c].max() for t,c in roles)
            if lo==hi:hi=lo+1
            edges=np.linspace(lo,hi,grid)
            for role in roles:bins[role]=edges
        for t,df in tables.items():
            model=api['TableContainerTopK']();model.name=t;model.size=len(df)
            for c in sorted({c for name,c in bins if name==t}):
                try:
                    col=api['KeyColumnTopK']();col.fit(df[[c]],bins[t,c],args)
                    model.key_hist[c]=col
                except Exception as e:self.failures[t+'.'+c+':key']=repr(e)
            for c in relevant[t]:
                try:
                    col=api['NonKeyColumnTopK']();col.fit(df[[c]],args)
                    model.non_key_hist[c]=col
                except Exception as e:self.failures[t+'.'+c+':filter']=repr(e)
            self.models[t]=model
        # Published STATS paths, in published overwrite order. Do not multiply
        # alternative keys of one table as if they were separate table atoms.
        if dataset=='stats':
            training_paths=[
                [('users','Id'),('badges','UserId'),('comments','UserId'),('votes','UserId'),('posts','OwnerUserId'),('postHistory','UserId')],
                [('posts','Id'),('postLinks','PostId'),('comments','PostId'),('postHistory','PostId'),('votes','PostId')],
                [('posts','Id'),('postLinks','RelatedPostId'),('comments','PostId'),('postHistory','PostId'),('votes','PostId')]]
        else:
            # IMDb has exactly the published six-role movie path. Other schemas
            # use one maximal path per domain, choosing the first declared role
            # when a table has alternative columns. No query answers are used.
            training_paths=[]
            for roles in domains.values():
                chosen={}
                for t,c in roles:chosen.setdefault(t,c)
                training_paths.append(list(chosen.items()))
        self.training_paths=training_paths
        for index,roles in enumerate(training_paths):
            path=sorted([t+'.'+c for t,c in roles],key=lambda x:('.Id' in x,x))
            roles=[tuple(v.split('.')) for v in path]
            try:
                hist=self.models[roles[0][0]].key_hist[roles[0][1]].pdf
                for t,c in roles[1:]:hist=hist.join(self.models[t].key_hist[c].pdf)
                top=api['get_dominating_items_in_histograms'](hist.top_k_container,n=4000,size=np.sum(hist.counts))
                for t,c in roles:
                    frame=tables[t];frame=frame[frame[c].isin([int(v) for v in top])]
                    self.models[t].jk_corrector[c]={a:pd.Series(frame[a].values,index=frame[c]).dropna().to_dict() for a in relevant[t] if a!=c}
            except Exception as e:self.failures['path_'+str(index)+':dominant_path']=repr(e)
        self.metrics={'preprocessing_seconds':time.perf_counter()-tick}

    def estimate(self, query):
        api=imports();atoms,domains,_=query
        if len(domains)>2:
            raise NotImplementedError('Upstream supports at most two join domains')
        if len(atoms)>1 and not domains:raise NotImplementedError('Cross product')
        if len({t for t,_,_,_ in atoms})!=len(atoms):raise NotImplementedError('Repeated table aliases')
        paths={axis:[] for _,_,axes,_ in atoms for axis in axes}
        bridge=None
        if len(domains)==2:
            bridges=[t for t,_,axes,_ in atoms if len(set(axes))==2]
            if len(bridges)!=1:raise NotImplementedError('Two-domain formula requires one bridge table')
            bridge=bridges[0]
        conditions={}
        for t,cols,axes,preds in atoms:
            if len(cols)>2 or len(set(axes))!=len(axes):raise NotImplementedError('Repeated or excessive domain bindings')
            # Match the native parser's set-to-list key ordering, including its
            # first-key choice for correction on bridge tables. Workers fix
            # PYTHONHASHSEED=0 before interpreter startup for reproducibility.
            keys=list(set(t+'.'+c for c in cols)) or [t+'.Id']
            for c,axis in zip(cols,axes):paths[axis].append(t+'.'+c)
            grouped={}
            for c,op,value in preds:
                if op==np.not_equal:raise NotImplementedError('Upstream != predicate unsupported')
                if c in cols:raise NotImplementedError('Upstream key predicates unsupported')
                d=grouped.setdefault(c,api['Domain'](-np.inf,np.inf,True,True))
                if op in (np.equal,np.greater,np.greater_equal):
                    d.merge_domain(api['Domain'](float(value),np.inf,op!=np.greater,True))
                if op in (np.equal,np.less,np.less_equal):
                    d.merge_domain(api['Domain'](-np.inf,float(value),True,op!=np.less))
            conditions[t]=[api['SingleTablePushedDownCondition'](t,keys,t+'.'+c,d,{},None) for c,d in grouped.items()] or [api['SingleTablePushedDownCondition'](t,keys,None,None,{},None)]
            for c in grouped:
                if c not in self.models[t].non_key_hist:raise NotImplementedError(self.failures.get(t+'.'+c+':filter','Missing filter histogram'))
                correction_key=keys[0].split('.')[1]
                if len(atoms)>1 and correction_key in ('Id','id') and c not in self.models[t].jk_corrector.get(correction_key,{}):raise NotImplementedError('Missing upstream dominant-key correction')
            for c in cols:
                if c not in self.models[t].key_hist:raise NotImplementedError(self.failures.get(t+'.'+c+':key','Missing key histogram'))
        if len(atoms)==1:return float(api['single_table_query'](self.models,conditions))
        paths=list(paths.values())
        for path in paths:path.sort(key=lambda x:('.Id' in x,x))
        first=api['multi_query_with_same_column'](self.models,conditions,[],[paths[0]])
        if len(paths)==1:return float(first)
        second=api['multi_query_with_same_column'](self.models,conditions,[],[paths[1]],b_disable_selectivity=True)
        return float(first*second/self.models[bridge].size)
