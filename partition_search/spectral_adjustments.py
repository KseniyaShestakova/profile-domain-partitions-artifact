"""Prespecified spectral ablations; no query answers used for fitting."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[key]='1'
import sys,json,time
from pathlib import Path
directory=str(Path(__file__).resolve().parent)
sys.path=[p for p in sys.path if p!=directory]
import select
sys.path.append(directory)
import numpy as np
from sklearn.cluster import MiniBatchKMeans
from sklearn.decomposition import TruncatedSVD
import real_objectives as reference

OUT=Path(directory)/'spectral_adjustments'
OUT.mkdir(exist_ok=True)
METHODS=('frequency','spectral','rank32','degree_preserved','heavy','degree_heavy')
SEEDS=(17,29,43,59,71,89)


def cluster(X,k,degree=None,heavy=0):
    """Optional exact heavy-key singletons consume the same total block budget."""
    n=len(X)
    if k==n:return np.arange(n,dtype=np.int32)
    order=np.argsort(-degree.sum(axis=1),kind='stable') if heavy else np.arange(n)
    tail=order[heavy:];labels=np.empty(n,np.int32)
    labels[order[:heavy]]=np.arange(heavy)
    model=MiniBatchKMeans(n_clusters=k-heavy,random_state=0,n_init=3,batch_size=4096,max_iter=50)
    labels[tail]=reference.nonempty(model.fit_predict(X[tail]),k-heavy)+heavy
    return labels


def build(feat,K):
    maps={m:{} for m in METHODS};times={m:0. for m in METHODS}
    for dom,(keys,D,P) in feat.items():
        k=min(K,len(keys));start=time.perf_counter()
        maps['frequency'][dom]=reference.nonempty(reference.base.labels_for(keys,D,P,k,'heavy_frequency'),k)
        times['frequency']+=time.perf_counter()-start
        start=time.perf_counter()
        profile=np.sqrt(P/np.maximum(P.sum(axis=1,keepdims=True),1))
        logd=np.log1p(D);logd/=np.maximum(np.sqrt(np.mean(logd**2,axis=0)),1)
        X=np.column_stack([profile,logd]);raw=D/np.maximum(np.sqrt(np.mean(D**2,axis=0)),1)
        feature_time=time.perf_counter()-start
        embeddings={};embedding_times={}
        for rank in (16,32):
            start=time.perf_counter()
            embeddings[rank]=TruncatedSVD(n_components=min(rank,X.shape[1]-1,len(keys)-1),random_state=0).fit_transform(X) if len(keys)>2 else X
            embedding_times[rank]=time.perf_counter()-start
        for method in METHODS[1:]:
            rank=32 if method=='rank32' else 16
            start=time.perf_counter();Z=embeddings[rank]
            # Appending raw degree AFTER SVD prevents dimensionality reduction
            # from discarding it. Equal fixed scaling; not accuracy-tuned.
            if method in ('degree_preserved','degree_heavy'):
                Z=np.column_stack([Z,raw])
            head=k//4 if method in ('heavy','degree_heavy') and k<len(keys) else 0
            maps[method][dom]=cluster(Z,k,D,head)
            times[method]+=feature_time+embedding_times[rank]+time.perf_counter()-start
    return maps,times


def sample(tables,budget,seed):
    rng=np.random.default_rng(seed);syn={}
    for table in sorted(tables):
        df=tables[table];n=len(df);take=n if budget is None else min(n,budget)
        ids=np.arange(n) if take==n else rng.choice(n,take,replace=False)
        syn[table]={c:np.ascontiguousarray(df[c].to_numpy()[ids]) for c in df}
        syn[table]['__w']=np.full(take,n/take)
    return syn


def run(name):
    start=time.perf_counter();tables,domains,queries,compiled=reference.load(name);load_seconds=time.perf_counter()-start
    start=time.perf_counter();feat,degree_seconds=reference.features(tables,domains);feature_seconds=time.perf_counter()-start
    old=json.loads((reference.OUT/(name+'.json')).read_text())
    result=dict(dataset=name,load_seconds=load_seconds,feature_seconds=feature_seconds,seeds=SEEDS,configs=[])
    all_maps={}
    for K in (32,64):
        maps_by_method,times=build(feat,K)
        for method,maps in maps_by_method.items():
            sizes={d:np.bincount(l) for d,l in maps.items()}
            mapbytes=sum(12*len(feat[d][0])+8*len(sizes[d]) for d in maps)
            for d,lab in maps.items():all_maps[f'{K}_{method}_{d}']=lab
            for budget,seed in [(None,17)]+[(8192,s) for s in SEEDS]:
                start=time.perf_counter();syn=sample(tables,budget,seed)
                for dom,columns in domains.items():
                    keys=feat[dom][0]
                    for t,c in columns:
                        values=syn[t][c];valid=np.isfinite(values);labels=np.full(len(values),-1,np.int32)
                        labels[valid]=maps[dom][np.searchsorted(keys,values[valid])];syn[t]['__b_'+c]=labels
                sample_seconds=time.perf_counter()-start
                payload=mapbytes+sum(v.nbytes for a in syn.values() for v in a.values())
                rows=[];start=time.perf_counter()
                for i,(q,c) in enumerate(zip(queries,compiled)):
                    pred=reference.predict(c,syn,sizes);truth=q['truth']
                    rows.append(dict(query=i,truth=truth,estimate=pred,qerror=max(max(truth,1)/max(pred,1),max(pred,1)/max(truth,1))))
                inference_seconds=time.perf_counter()-start
                if budget is None:
                    for i in (0,len(queries)//2,len(queries)-1):
                        checked=reference.sql_check(compiled[i],syn,sizes)
                        assert np.isclose(checked,rows[i]['estimate'],rtol=1e-9,atol=1e-6)
                if method in ('frequency','spectral') and seed in (17,29,43):
                    previous=next(c for c in old['configs'] if c['K']==K and c['method']==method and c['seed']==seed and c['budget']==budget)
                    assert payload==previous['payload_bytes']
                    assert np.allclose([r['estimate'] for r in rows],[r['estimate'] for r in previous['rows']],rtol=1e-10,atol=1e-6),(name,K,method)
                result['configs'].append(dict(K=K,method=method,budget=budget,seed=seed,payload_bytes=payload,
                    partition_seconds=times[method]+(degree_seconds if method=='frequency' else feature_seconds),
                    sample_assignment_seconds=sample_seconds,inference_seconds=inference_seconds,rows=rows))
            print(name,K,method,flush=True)
        for budget,seed in [(None,17)]+[(8192,s) for s in SEEDS]:
            assert len({c['payload_bytes'] for c in result['configs'] if c['K']==K and c['budget']==budget and c['seed']==seed})==1
        (OUT/(name+'.json')).write_text(json.dumps(result,indent=2))
        np.savez_compressed(OUT/(name+'_maps.npz'),**all_maps,**{d+'_keys':v[0] for d,v in feat.items()})


def summarize():
    lines=[];summary=[]
    for name in ('stats','imdb_1pct','tpch_0.1'):
        data=json.loads((OUT/(name+'.json')).read_text())
        for K in (32,64):
            lines.append(f'{name} K={K}: method | sampled median/p95 | fresh median/p95 | full median/p95 | build seconds')
            for method in METHODS:
                configs=[c for c in data['configs'] if c['K']==K and c['method']==method]
                full=next(c for c in configs if c['budget'] is None)
                sampled=[c for c in configs if c['budget'] is not None]
                q=[r['qerror'] for c in sampled for r in c['rows']]
                fresh=[r['qerror'] for c in sampled if c['seed'] in SEEDS[3:] for r in c['rows']]
                fq=[r['qerror'] for r in full['rows']]
                metrics=dict(dataset=name,K=K,method=method,median=float(np.median(q)),p95=float(np.quantile(q,.95)),
                             fresh_median=float(np.median(fresh)),fresh_p95=float(np.quantile(fresh,.95)),
                             full_median=float(np.median(fq)),full_p95=float(np.quantile(fq,.95)),
                             partition_seconds=full['partition_seconds'],payload_bytes=sampled[0]['payload_bytes'])
                summary.append(metrics)
                lines.append(f'{method} | {metrics["median"]:.4f}/{metrics["p95"]:.4f} | {metrics["fresh_median"]:.4f}/{metrics["fresh_p95"]:.4f} | {metrics["full_median"]:.4f}/{metrics["full_p95"]:.4f} | {metrics["partition_seconds"]:.3f}')
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2));(OUT/'report.txt').write_text('\n'.join(lines)+'\n')
    print('\n'.join(lines))


if __name__=='__main__':
    for name in ('stats','imdb_1pct','tpch_0.1'):run(name)
    summarize()
