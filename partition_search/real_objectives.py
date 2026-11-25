"""Matched-row real-data partition pilot; AGM uses DISTINCT unfiltered supports."""
import os
for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[name]='1'
import sys, json, time
from pathlib import Path
# The existing select.py experiment must not shadow the standard-library module.
script_dir=str(Path(__file__).resolve().parent)
sys.path=[p for p in sys.path if p!=script_dir]
import select
sys.path.append(script_dir)
import numpy as np
import pandas as pd
from sklearn.cluster import MiniBatchKMeans
from sklearn.decomposition import TruncatedSVD
import search as base

OUT=Path(__file__).resolve().parent/'real_objectives'
OUT.mkdir(exist_ok=True)


def load(name):
    if name!='stats':
        tables,domains,queries,_=base.load(name)
        compiled=base.compile_queries(queries,domains)
    else:
        db,_=base.ex.bm.load()
        tables={t:db.execute('SELECT * FROM '+t).df() for cols in (base.ex.bm.USER,base.ex.bm.POST) for t in cols}
        db.close()
        domains={d:[(t,c) for t,cs in cols.items() for c in cs] for d,cols in [('u',base.ex.bm.USER),('p',base.ex.bm.POST)]}
        queries=json.loads((base.ROOT/'real_ce_benchmark/results.json').read_text())['rows']
        compiled=[base.ex.compile_query(q['sql']) for q in queries]
        for df in tables.values():
            for c in df:
                if pd.api.types.is_datetime64_any_dtype(df[c].dtype):
                    v=df[c].to_numpy(dtype='datetime64[us]')
                    df[c]=np.where(np.isnat(v),np.nan,v.astype(np.int64).astype(float))
                else:
                    df[c]=df[c].to_numpy(dtype=float,na_value=np.nan)
        compiled=[([(t,keys,axes,[(c,op,float(v.astype('datetime64[us]').astype(np.int64)) if isinstance(v,np.datetime64) else v) for c,op,v in preds]) for t,keys,axes,preds in fs],ds,degs) for fs,ds,degs in compiled]
    return tables,domains,queries,compiled


def features(tables,domains):
    result={};degree_seconds=0.
    for domain,columns in domains.items():
        tick=time.perf_counter()
        keys=np.unique(np.concatenate([tables[t][c].dropna().to_numpy() for t,c in columns]))
        degree_seconds+=time.perf_counter()-tick
        degree=[]; profiles=[]
        for table,key in columns:
            tick=time.perf_counter()
            df=tables[table]; valid=df[key].notna().to_numpy(); ix=np.searchsorted(keys,df[key].to_numpy()[valid])
            degree.append(np.bincount(ix,minlength=len(keys)))
            degree_seconds+=time.perf_counter()-tick
            for col in df:
                if col==key: continue
                values=df[col].to_numpy()[valid]; finite=np.isfinite(values)
                edges=np.unique(np.quantile(values[finite],np.linspace(0,1,9)[1:-1])) if finite.any() else np.array([])
                codes=np.searchsorted(edges,values);codes[~finite]=len(edges)+1
                hist=np.bincount(ix*(len(edges)+2)+codes,minlength=len(keys)*(len(edges)+2)).reshape(len(keys),-1)
                profiles.append(hist)
        D=np.column_stack(degree).astype(float)
        P=np.column_stack(profiles).astype(float) if profiles else D.copy()
        result[domain]=(keys,D,P)
    return result,degree_seconds


def nonempty(labels,k):
    labels=labels.copy()
    for empty in np.flatnonzero(np.bincount(labels,minlength=k)==0):
        sizes=np.bincount(labels,minlength=k); donor=np.argmax(sizes)
        labels[np.flatnonzero(labels==donor)[-1]]=empty
    assert np.all(np.bincount(labels,minlength=k)>0)
    return labels.astype(np.int32)


def entropy_loss(P,labels,k):
    totals=np.zeros((k,P.shape[1])); np.add.at(totals,labels,P)
    denominator=np.maximum(totals.sum(axis=1,keepdims=True),1)
    probabilities=totals/denominator
    return float(-np.sum(totals*np.log(np.maximum(probabilities,1e-300))))


def entropy_refine(P,labels,k,iterations=12):
    # Multinomial context model: assign each key to the context distribution
    # minimizing cross entropy. Counts preserve high-frequency key importance.
    for _ in range(iterations):
        totals=np.full((k,P.shape[1]),1e-6);np.add.at(totals,labels,P)
        logp=np.log(totals/totals.sum(axis=1,keepdims=True))
        updated=np.empty(len(P),np.int32)
        for start in range(0,len(P),4096):
            updated[start:start+4096]=np.argmin(-P[start:start+4096]@logp.T,axis=1)
        updated=nonempty(updated,k)
        if np.array_equal(updated,labels): break
        labels=updated
    return labels


def candidate_maps(feat,K):
    candidates={m:{} for m in ['frequency','spectral0','spectral1','entropy0','entropy1']}
    times=dict.fromkeys(candidates,0.)
    for dom,(keys,D,P) in feat.items():
        k=min(K,len(keys))
        start=time.perf_counter()
        frequency=base.labels_for(keys,D,P,k,'heavy_frequency')
        candidates['frequency'][dom]=nonempty(frequency,k)
        times['frequency']+=time.perf_counter()-start
        start=time.perf_counter()
        # Hellinger profiles + normalized log-degree features. Truncated SVD
        # replaces dense key-by-key eigendecomposition at realistic domain sizes.
        profile=np.sqrt(P/np.maximum(P.sum(axis=1,keepdims=True),1))
        logd=np.log1p(D);logd/=np.maximum(np.sqrt(np.mean(logd**2,axis=0)),1)
        X=np.column_stack([profile,logd])
        embedding=TruncatedSVD(n_components=min(16,X.shape[1]-1,len(keys)-1),random_state=0).fit_transform(X) if len(keys)>2 else X
        shared=time.perf_counter()-start
        for seed in (0,1):
            start=time.perf_counter()
            lab=MiniBatchKMeans(n_clusters=k,random_state=seed,n_init=3,batch_size=4096,max_iter=50).fit_predict(embedding)
            lab=nonempty(lab,k); candidates['spectral'+str(seed)][dom]=lab
            times['spectral'+str(seed)]+=shared+time.perf_counter()-start
            start=time.perf_counter()
            initial=candidates['frequency'][dom] if seed==0 else lab
            candidates['entropy'+str(seed)][dom]=entropy_refine(P,initial.copy(),k)
            times['entropy'+str(seed)]+=time.perf_counter()-start
    times['entropy0']+=times['frequency'];times['entropy1']+=times['spectral1']
    return candidates,times


def support_templates(tables,compiled,feat):
    templates={};arrays={}
    for factors,doms,_ in compiled:
        signature=tuple((t,tuple(keys),tuple(axes)) for t,keys,axes,_ in factors),tuple(doms)
        if signature in templates: continue
        atoms=[]
        for t,keys,axes,_ in factors:
            identifier=(t,tuple(keys),tuple(doms[a] for a in axes))
            if identifier not in arrays:
                values=tables[t][keys].dropna().drop_duplicates().to_numpy()
                arrays[identifier]=[np.searchsorted(feat[doms[a]][0],values[:,j]) for j,a in enumerate(axes)]
            atoms.append((identifier,axes))
        templates[signature]=(atoms,doms)
    return list(templates.values()),arrays


def support_width(maps,templates,arrays):
    total=0.
    for atoms,doms in templates:
        assert 1<=len(doms)<=2
        sizes=[np.bincount(maps[d]).astype(float) for d in doms]
        shape=tuple(len(s) for s in sizes)
        volume=np.ones(shape)
        for axis,s in enumerate(sizes):
            target=[1]*len(shape);target[axis]=len(s);volume*=s.reshape(target)
        factors=[]
        for identifier,axes in atoms:
            codes=np.zeros(len(arrays[identifier][0]),np.int64)
            dims=[]
            for idx,axis in zip(arrays[identifier],axes):
                dims.append(shape[axis]);codes=codes*shape[axis]+maps[doms[axis]][idx]
            values=np.bincount(codes,minlength=int(np.prod(dims))).reshape(dims)
            if axes==[1,0]:values=values.T
            target=[1]*len(shape)
            for axis in axes: target[axis]=shape[axis]
            factors.append((values.reshape(target),set(axes)))
        # Exact AGM for <=2 variables with unary domain factors: either a
        # binary edge, or one unary edge/domain for each variable.
        def upper(fs):
            if len(shape)==1:
                return np.minimum.reduce(np.broadcast_arrays(volume,*[f for f,a in fs]))
            ux=sizes[0][:,None];uy=sizes[1][None,:];binaries=[]
            for f,a in fs:
                if a=={0}: ux=np.minimum(ux,f)
                elif a=={1}:uy=np.minimum(uy,f)
                else:binaries.append(f)
            return np.minimum.reduce(np.broadcast_arrays(ux*uy,*binaries))
        U=upper(factors);L=np.zeros(shape)
        # Two deterministic atom orders; first-failure decomposition.
        for ordered in (factors,list(reversed(factors))):
            failed=np.zeros(shape);prefix=[]
            for f,axes in ordered:
                capacity=np.ones([shape[i] if i in axes else 1 for i in range(len(shape))])
                for axis in axes:
                    target=[1]*len(shape);target[axis]=shape[axis];capacity*=sizes[axis].reshape(target)
                assert np.all(f<=capacity+1e-8)
                failed+=upper(prefix+[(capacity-f,axes)])
                prefix.append((f,axes))
            L=np.maximum(L,volume-failed)
        total+=float((U-L).sum()/volume.sum())
    return total/max(1,len(templates))


def profile_scores(feat,maps):
    entropy=degree=0.
    for dom,(_,D,P) in feat.items():
        lab=maps[dom];k=lab.max()+1
        entropy+=entropy_loss(P,lab,k)/max(entropy_loss(P,np.zeros(len(P),int),1),1)
        X=D/np.maximum(np.sqrt(np.mean(D**2,axis=0)),1)
        sums=np.zeros((k,X.shape[1]));np.add.at(sums,lab,X)
        degree+=float(np.sum((X-sums[lab]/np.bincount(lab)[lab,None])**2)/max(np.sum((X-X.mean(axis=0))**2),1e-12))
    return entropy/len(feat),degree/len(feat)


def predict(compiled,syn,sizes):
    factors,doms,degrees=compiled;shape=tuple(len(sizes[d]) for d in doms);joint=np.ones(shape)
    for t,keys,axes,preds in factors:
        a=syn[t];mask=np.ones(len(a['__w']),bool)
        for c,op,v in preds: mask&=op(a[c],v)
        for key in keys:mask&=a['__b_'+key]>=0
        codes=np.zeros(mask.sum(),np.int64);dims=tuple(shape[axis] for axis in axes)
        for key,n in zip(keys,dims): codes=codes*n+a['__b_'+key][mask]
        f=np.bincount(codes,weights=a['__w'][mask],minlength=int(np.prod(dims))).reshape(dims)
        if axes==[1,0]:f=f.T
        target=[1]*len(shape)
        for axis in axes:target[axis]=shape[axis]
        joint*=f.reshape(target)
    for axis,(dom,degree) in enumerate(zip(doms,degrees)):
        target=[1]*len(shape);target[axis]=shape[axis]
        joint*=sizes[dom].astype(float).reshape(target)**(1-degree)
    return float(joint.sum())


def sql_check(compiled,syn,sizes,block=True):
    """Independent DuckDB grouped join, including filters and normalization."""
    db=base.engine.connect();ctes=[];conditions=[];sources=[];terms=[];seen={}
    operations={np.equal:'=',np.not_equal:'<>',np.greater:'>',np.greater_equal:'>=',np.less:'<',np.less_equal:'<='}
    factors,doms,degrees=compiled
    for i,(t,keys,axes,preds) in enumerate(factors):
        db.register('input'+str(i),pd.DataFrame(syn[t]))
        fields=[];where=[]
        for key,axis in zip(keys,axes):
            col='__b_'+key if block else key
            fields.append(f'"{col}" AS v{axis}')
            where.append(f'"{col}" >= 0' if block else f'"{col}" IS NOT NULL')
            if axis in seen:conditions.append(f'g{i}.v{axis}={seen[axis]}.v{axis}')
            else:seen[axis]='g'+str(i)
        for col,op,value in preds:where.append(f'"{col}" {operations[op]} {float(value)}')
        group=','.join('v'+str(a) for a in axes)
        ctes.append(f'g{i} AS (SELECT '+','.join(fields)+', SUM(__w) AS w FROM input'+str(i)+' WHERE '+(' AND '.join(where) or 'TRUE')+' GROUP BY '+group+')')
        sources.append('g'+str(i));terms.append('g'+str(i)+'.w')
    if block:
        for axis,(dom,degree) in enumerate(zip(doms,degrees)):
            name='size'+str(axis);db.register(name,pd.DataFrame(dict(b=np.arange(len(sizes[dom])),n=sizes[dom])))
            sources.append(name);conditions.append(f'{name}.b={seen[axis]}.v{axis}')
            terms.append(f'POWER({name}.n,{1-degree})')
    query='WITH '+','.join(ctes)+' SELECT COALESCE(SUM('+ '*'.join(terms)+'),0) FROM '+','.join(sources)+' WHERE '+(' AND '.join(conditions) or 'TRUE')
    value=float(db.execute(query).fetchone()[0]);db.close();return value


def main(name):
    start=time.perf_counter();tables,domains,queries,compiled=load(name);load_seconds=time.perf_counter()-start
    start=time.perf_counter();feat,degree_seconds=features(tables,domains);feature_seconds=time.perf_counter()-start
    start=time.perf_counter();templates,arrays=support_templates(tables,compiled,feat);support_seconds=time.perf_counter()-start
    result=dict(dataset=name,load_seconds=load_seconds,feature_seconds=feature_seconds,degree_seconds=degree_seconds,support_seconds=support_seconds,
                query_count=len(queries),table_rows={t:len(df) for t,df in tables.items()},configs=[])
    for K in (32,64):
        start=time.perf_counter();candidates,times=candidate_maps(feat,K);portfolio_seconds=time.perf_counter()-start
        start=time.perf_counter();scores={}
        for label,maps in candidates.items():
            ent,degree=profile_scores(feat,maps);width=support_width(maps,templates,arrays)
            scores[label]=dict(entropy=ent,degree=degree,agm_width=width)
        score_seconds=time.perf_counter()-start
        scale={key:max(scores['frequency'][key],1e-12) for key in scores['frequency']}
        chosen=dict(frequency='frequency',spectral='spectral0',entropy='entropy0',
                    agm=min(scores,key=lambda m:scores[m]['agm_width']),
                    hybrid=min(scores,key=lambda m:sum(scores[m][key]/scale[key] for key in scale)))
        for method,label in chosen.items():
            maps=candidates[label];sizes={d:np.bincount(l) for d,l in maps.items()}
            prep=portfolio_seconds+score_seconds+support_seconds if method in ('agm','hybrid') else times[label]
            mapbytes=sum(len(feat[d][0])*12+len(sizes[d])*8 for d in maps)
            for budget,seed in [(None,17)]+[(8192,s) for s in (17,29,43)]:
                start=time.perf_counter();rng=np.random.default_rng(seed);syn={}
                for t in sorted(tables):
                    df=tables[t];n=len(df);take=n if budget is None else min(n,budget)
                    ids=np.arange(n) if take==n else rng.choice(n,take,replace=False)
                    syn[t]={c:np.ascontiguousarray(df[c].to_numpy()[ids]) for c in df}
                    syn[t]['__w']=np.full(take,n/take)
                sample_seconds=time.perf_counter()-start
                start=time.perf_counter()
                for dom,columns in domains.items():
                    keys=feat[dom][0]
                    for t,c in columns:
                        values=syn[t][c];valid=np.isfinite(values);labels=np.full(len(values),-1,np.int32)
                        labels[valid]=maps[dom][np.searchsorted(keys,values[valid])];syn[t]['__b_'+c]=labels
                assignment_seconds=time.perf_counter()-start
                payload=mapbytes+sum(v.nbytes for a in syn.values() for v in a.values())
                start=time.perf_counter();rows=[]
                for i,(q,c) in enumerate(zip(queries,compiled)):
                    est=predict(c,syn,sizes);truth=q['truth']
                    rows.append(dict(query=i,truth=truth,estimate=est,qerror=max(max(truth,1)/max(est,1),max(est,1)/max(truth,1))))
                inference_seconds=time.perf_counter()-start
                if budget is None:
                    for i in (0,len(queries)//2,len(queries)-1):
                        checked=sql_check(compiled[i],syn,sizes)
                        assert np.isclose(checked,rows[i]['estimate'],rtol=1e-9,atol=1e-6),(name,method,i,checked,rows[i])
                        exact=sql_check(compiled[i],syn,sizes,block=False)
                        assert np.isclose(exact,rows[i]['truth'],rtol=1e-9,atol=1e-6),(name,i,exact,rows[i]['truth'])
                feature_cost=degree_seconds if method=='frequency' else feature_seconds
                config=dict(K=K,method=method,selected=label,budget=budget,seed=seed,payload_bytes=payload,
                            partition_seconds=feature_cost+prep,sample_seconds=sample_seconds,assignment_seconds=assignment_seconds,
                            inference_seconds=inference_seconds,scores=scores,rows=rows)
                result['configs'].append(config)
            print(name,K,method,label,'median',np.median([r['qerror'] for r in rows]),'prep',feature_cost+prep,flush=True)
        for budget,seed in [(None,17)]+[(8192,s) for s in (17,29,43)]:
            assert len({c['payload_bytes'] for c in result['configs'] if c['K']==K and c['budget']==budget and c['seed']==seed})==1
        (OUT/(name+'.json')).write_text(json.dumps(result,indent=2))


if __name__=='__main__':
    for name in sys.argv[1:] or ['stats','imdb_1pct','tpch_0.1']: main(name)
