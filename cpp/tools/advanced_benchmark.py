"""Real-data parity, q-error, and serial same-host timing at K=64, M=8192.

Run with the repository's bc-env Python. All numerical libraries use one thread.
The portable backend is measured against an independent Python implementation;
sklearn replay is separately checked against historical exported partitions.
"""
import os
for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):
    os.environ[name]='1'
import sys,json,time,gc,argparse,importlib.util
from pathlib import Path
import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.cluster import MiniBatchKMeans
import native_api as native
import advanced_reference as portable
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('sampling_reference',ROOT/'sampling_study/run.py')
study=importlib.util.module_from_spec(spec);spec.loader.exec_module(study)
ref=study.ref
OUT=ROOT/'cpp/benchmarks/advanced';OUT.mkdir(exist_ok=True)
FIX=ROOT/'cpp/fixtures/advanced';FIX.mkdir(exist_ok=True)
OPS={np.equal:0,np.not_equal:1,np.less:2,np.less_equal:3,np.greater:4,np.greater_equal:5}


def timed(function,*args,**kwargs):
    start=time.perf_counter();value=function(*args,**kwargs)
    return value,time.perf_counter()-start


def native_features(tables,domains):
    features={}
    for domain,roles in domains.items():
        keys=np.unique(np.concatenate([tables[t][c].dropna().to_numpy() for t,c in roles]))
        degrees=[];profiles=[]
        for table,key in roles:
            df=tables[table];valid=np.isfinite(df[key].to_numpy())
            columns=[c for c in df if c!=key]
            data=np.ascontiguousarray(df[columns].to_numpy()[valid],dtype=float)
            D,P=native.profiles(keys,df[key].to_numpy()[valid],data)
            degrees.append(D)
            if P.shape[1]:profiles.append(P)
        D=np.column_stack(degrees)
        P=np.column_stack(profiles) if profiles else D.copy()
        features[domain]=(keys,D,P)
    return features


def legacy_fit(D,P,method,K=64):
    k=min(K,len(D));h=k//4 if method=='degree_heavy' and k<len(D) else 0
    X=portable.features(D,P)
    svd=TruncatedSVD(n_components=min(16,X.shape[1]-1,len(D)-1),random_state=0)
    Z=svd.fit_transform(X)
    if method in ('degree_preserved','degree_heavy'):
        Z=np.column_stack([Z,D/np.maximum(np.sqrt(np.mean(D*D,axis=0)),1)])
    order=np.argsort(-D.sum(axis=1),kind='stable') if h else np.arange(len(D))
    model=MiniBatchKMeans(n_clusters=k-h,random_state=0,n_init=3,batch_size=4096,max_iter=50)
    labels=np.empty(len(D),np.uint32);labels[order[:h]]=np.arange(h)
    raw=np.zeros(len(D),np.uint32);raw[order[h:]]=model.fit_predict(Z[order[h:]])
    labels[order[h:]]=portable.repair(raw[order[h:]],k-h)+h
    return labels,svd.components_.T,model.cluster_centers_,h,raw


def contexts(tables,domains,compiled):
    (categories,workload,metadata),python_seconds=timed(study.context_codes,tables,domains,compiled)
    start=time.perf_counter();native_categories={};native_workload={}
    joincols={t:{c for roles in domains.values() for tt,c in roles if tt==t} for t in tables}
    training={t:[] for t in tables};seen={t:set() for t in tables}
    for qi,(factors,_,_) in enumerate(compiled):
        if qi%2:continue
        for t,_,_,preds in factors:
            key=tuple((c,op.__name__,str(v)) for c,op,v in preds)
            if preds and key not in seen[t] and len(training[t])<24:
                training[t].append(preds);seen[t].add(key)
    for t,df in tables.items():
        # Sorted names reproduce the Python max((cardinality,name)) tie-break.
        nonkeys=sorted(set(df.columns)-joincols[t])
        native_categories[t]=native.context(df[nonkeys].to_numpy(dtype=float))
        cols=list(df.columns)
        predicates=[[(cols.index(c),OPS[op],float(v)) for c,op,v in group] for group in training[t]]
        native_workload[t]=native.workload(df.to_numpy(dtype=float),predicates)
        assert np.array_equal(categories[t],native_categories[t]),('attribute contexts',t)
        assert np.array_equal(workload[t],native_workload[t]),('workload contexts',t)
    return categories,workload,metadata,python_seconds,time.perf_counter()-start


def write_fixture(sample,tables,keys,maps,compiled,expected):
    sizes={d:np.bincount(l) for d,l in maps.items()}
    path=FIX/'synopsis.txt';query_path=FIX/'queries.txt'
    with path.open('w') as f:
        f.write(f'CARDEST_SYNOPSIS_V1\n{len(maps)}\n')
        for d,labels in maps.items():
            f.write(f'{json.dumps(d)} {len(sizes[d])} {len(labels)}\n')
            f.write(' '.join(map(str,sizes[d]))+'\n')
            f.writelines(f'{int(k)} {int(b)}\n' for k,b in zip(keys[d],labels))
        f.write(f'{len(sample)}\n')
        for t,a in sample.items():
            cols=[c for c in a if not c.startswith('__')]
            f.write(f'{json.dumps(t)} {len(a["__w"])} {len(tables[t])} {len(cols)}\n')
            f.write(' '.join(map(repr,a['__w'].tolist()))+'\n')
            for c in cols:
                values=a[c];valid=np.isfinite(values)
                integer=bool(np.all(values[valid]==np.trunc(values[valid])))
                f.write(f'{json.dumps(c)} {"I" if integer else "F"}\n')
                f.writelines(f'{int(ok)} {(int(v) if integer else float(v)) if ok else 0}\n' for v,ok in zip(values,valid))
    with query_path.open('w') as f:
        f.write(f'CARDEST_QUERIES_V1\n{len(compiled)}\n')
        for i,(factors,doms,_) in enumerate(compiled):
            f.write(f'"{i}" 0 {expected[i]!r}\n{len(doms)} {len(factors)}\n')
            f.write(' '.join(map(json.dumps,doms))+'\n')
            for t,cols,axes,preds in factors:
                f.write(f'{json.dumps(t)} {len(cols)} {len(preds)}\n')
                for c,v in zip(cols,axes):f.write(f'{json.dumps(c)} {v}\n')
                for c,op,v in preds:f.write(f'{json.dumps(c)} {OPS[op]} F {float(v)!r}\n')
    return path,query_path


def run(name,seeds,repeats,skip_fit=False):
    print('LOAD',name,flush=True)
    tables,domains,queries,compiled,keys,legacy_maps,old=study.load(name)
    result={'dataset':name,'K':64,'budget':8192,'seeds':seeds,'configs':[],
            'timing_scope':'in-memory preprocessing; both use shared Python table ingestion, domain encoding, SQL compilation and sample materialization; inference excludes load/setup for both',
            'fits':{},'feature_parity':None}
    maps_by_method={'frequency':legacy_maps['frequency']}
    if not skip_fit:
        (python_features,_),pt=timed(ref.features,tables,domains)
        features,nt=timed(native_features,tables,domains)
        for d in domains:
            for a,b in zip(python_features[d],features[d]):assert np.array_equal(a,b),('profiles',name,d)
        result['features']={'python_seconds':pt,'native_seconds':nt};result['feature_parity']=True
        del python_features;gc.collect()
        for method in ('degree_preserved','degree_heavy'):
            portable_maps={};pt=nt=lt=at=0.;replay_overrides={}
            for d,(k,D,P) in features.items():
                options=dict(K=64,preserve=True,protect=method=='degree_heavy')
                py,elapsed=timed(portable.fit,D,P,**options);pt+=elapsed
                cpp,elapsed=timed(native.fit,D,P,**options);nt+=elapsed
                assert np.array_equal(py[0],cpp[0]),('native fitting labels',name,d,method,int(np.sum(py[0]!=cpp[0])))
                portable_maps[d]=cpp[0]
                if len(k)>64 and name!='imdb_full':
                    legacy,elapsed=timed(legacy_fit,D,P,method);lt+=elapsed
                    raw=native.assign(D,P,legacy[1],legacy[2],True,legacy[3],raw=True)
                    tail=np.ones(len(D),bool)
                    if legacy[3]:tail[np.argsort(-D.sum(axis=1),kind='stable')[:legacy[3]]]=False
                    differing=np.flatnonzero((raw!=legacy[4])&tail)
                    # Only numerical nearest-center ties may be overridden.
                    # No query answers are involved in these training decisions.
                    if len(differing):
                        Z=portable.embedding(D,P,legacy[1]);C=legacy[2]
                        scores=-2*Z[differing]@C.T+(C*C).sum(axis=1)
                        delta=np.abs(scores[np.arange(len(differing)),raw[differing]]-scores[np.arange(len(differing)),legacy[4][differing]])
                        assert np.all(delta<=1e-8*np.maximum(1,np.max(np.abs(scores),axis=1))),('non-tie replay discrepancy',name,d)
                    replay_overrides[d]=len(differing)
                    replay,elapsed=timed(native.assign,D,P,legacy[1],legacy[2],True,legacy[3],overrides=(differing,legacy[4][differing]));at+=elapsed
                    assert np.array_equal(legacy[0],replay),('sklearn replay',name,d,method)
                    assert np.array_equal(legacy[0],legacy_maps[method][d]),('historical map reproduction',name,d,method)
            maps_by_method['native_'+method]=portable_maps
            result['fits'][method]={'python_portable_seconds':pt,'native_fit_seconds':nt,'sklearn_fit_seconds':lt,'native_replay_seconds':at,'labels_identical':True,'sklearn_tie_overrides':replay_overrides}
            print('FIT',name,method,result['fits'][method],flush=True)
        del features;gc.collect()
    maps_by_method.update({'legacy_'+m:legacy_maps[m] for m in ('degree_preserved','degree_heavy')})
    category,workload,metadata,pt,nt=contexts(tables,domains,compiled)
    result['contexts']={'python_seconds':pt,'native_seconds':nt,'identical':True}
    for method,maps in maps_by_method.items():
        strategy='uniform' if method=='frequency' else ('block' if method.endswith('heavy') else 'workload_block')
        full={t:{c:np.ascontiguousarray(df[c].to_numpy()) for c in df} for t,df in tables.items()}
        table_blocks={t:[] for t in tables}
        for d,roles in domains.items():
            for t,c in roles:
                v=full[t][c];valid=np.isfinite(v);b=np.full(len(v),-1,np.int32)
                b[valid]=maps[d][np.searchsorted(keys[d],v[valid])]
                full[t]['__b_'+c]=b;table_blocks[t].append(b)
        sizes={d:np.bincount(l) for d,l in maps.items()}
        for seed in seeds:
            sample={};pt=nt=0.;plans=[]
            for ti,t in enumerate(sorted(tables)):
                blocks=np.column_stack(table_blocks[t])
                ctx=workload[t] if strategy=='workload_block' else np.zeros(len(tables[t]),np.uint32)
                # A table-specific stream is part of the portable contract.
                arguments=(blocks,ctx,8192,seed+1009*ti,strategy=='uniform')
                py,elapsed=timed(portable.sample,*arguments);pt+=elapsed
                cpp,elapsed=timed(native.sample,*arguments);nt+=elapsed
                for a,b in zip(py,cpp):assert np.array_equal(a,b),('sample parity',name,method,t,seed)
                ids,w,labels,counts,take,shift=cpp
                sample[t]={c:np.ascontiguousarray(v[ids]) for c,v in full[t].items()}
                sample[t]['__w']=w
                plans.append({'table':t,'groups':len(counts),'shift':shift,'rows':len(ids)})
            estimates=np.array([ref.predict(c,sample,sizes) for c in compiled]);times=[]
            for repeat in range(repeats):
                rt=[]
                for c in compiled:
                    _,elapsed=timed(ref.predict,c,sample,sizes);rt.append(elapsed)
                times.append(rt)
            paths=write_fixture(sample,tables,keys,maps,compiled,estimates)
            actual,cpp_times,setup,cache=native.inference(*paths,len(compiled),repeats)
            assert np.allclose(estimates,actual,rtol=1e-8,atol=1e-6),('inference parity',name,method,seed)
            truth=np.array([q['truth'] for q in queries],float)
            q=np.maximum(np.maximum(estimates,1)/np.maximum(truth,1),np.maximum(truth,1)/np.maximum(estimates,1))
            payload=sum(12*len(keys[d])+8*len(sizes[d]) for d in domains)+sum(v.nbytes for a in sample.values() for v in a.values())
            config={'partition':method,'sampling':strategy,'seed':seed,'payload_bytes':payload,
                    'median_q':float(np.median(q)),'p95_q':float(np.quantile(q,.95)),
                    'heldout_median_q':float(np.median(q[1::2])),'heldout_p95_q':float(np.quantile(q[1::2],.95)),
                    'false_zeros':int(np.sum((truth>0)&(estimates==0))),
                    'python_sampling_seconds':pt,'native_sampling_seconds':nt,
                    'python_inference_seconds':np.median(times,axis=0).tolist(),
                    'native_inference_seconds':np.median(cpp_times,axis=0).tolist(),
                    'native_setup_seconds':setup,'cached_block_bytes':cache,'plans':plans,
                    'max_relative_difference':float(np.max(np.abs(actual-estimates)/np.maximum(1,np.abs(estimates)))),
                    'estimates':estimates.tolist(),'cpp_estimates':actual.tolist(),'qerrors':q.tolist()}
            result['configs'].append(config)
            (OUT/(name+'.json')).write_text(json.dumps(result,indent=2))
            print('RESULT',name,method,seed,'q',config['median_q'],config['p95_q'],'sample',pt,nt,'infer ms',1000*np.median(times),1000*np.median(cpp_times),flush=True)
        del full;gc.collect()
    assert len({c['payload_bytes'] for c in result['configs']})==1
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('datasets',nargs='*',default=['stats'])
    parser.add_argument('--seeds',nargs='+',type=int,default=[17,29,43]);parser.add_argument('--repeats',type=int,default=7)
    parser.add_argument('--skip-fit',action='store_true')
    args=parser.parse_args()
    for name in args.datasets:run(name,args.seeds,args.repeats,args.skip_fit)
