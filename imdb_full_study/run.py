"""Full-row IMDb/JOB-light comparison, using bounded-memory numeric profiles."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[key]='1'
import sys,json,time,select,gc
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
ROOT=Path(__file__).resolve().parent
sys.path.append(str(ROOT.parent/'partition_search'))
import real_objectives as ref
import spectral_adjustments as spec


def connect():
    db=duckdb.connect(str(ROOT/'data/imdb_full.duckdb'),read_only=True)
    db.execute('SET threads=1');db.execute("SET memory_limit='4GB'")
    return db


def features(tables,keys):
    """Same quantile profiles, allocated once in float32 rather than stacked."""
    start=time.perf_counter();n=len(keys);D=np.zeros((n,len(tables)),np.float32)
    descriptors=[];degree_seconds=0.
    for table in sorted(tables):
        df=tables[table];key='id' if table=='title' else 'movie_id'
        for col in df:
            if col==key:continue
            v=df[col].to_numpy();valid=np.isfinite(v)
            edges=np.unique(np.quantile(v[valid],np.linspace(0,1,9)[1:-1]))
            descriptors.append((table,col,edges,len(edges)+2))
    P=np.zeros((n,sum(x[3] for x in descriptors)),np.float32)
    offset=0
    for j,table in enumerate(sorted(tables)):
        df=tables[table];key='id' if table=='title' else 'movie_id'
        tick=time.perf_counter();ix=np.searchsorted(keys,df[key].to_numpy())
        assert np.array_equal(keys[ix],df[key].to_numpy())
        D[:,j]=np.bincount(ix,minlength=n);degree_seconds+=time.perf_counter()-tick
        for t,col,edges,width in descriptors:
            if t!=table:continue
            v=df[col].to_numpy();code=np.searchsorted(edges,v);code[~np.isfinite(v)]=width-1
            histogram=np.bincount(ix*width+code,minlength=n*width).reshape(n,width)
            assert histogram.max()<2**24
            P[:,offset:offset+width]=histogram;offset+=width
            del code,histogram
        del ix
        print('profiles',table,flush=True)
    elapsed=time.perf_counter()-start
    return {'movie':(keys,D,P)},elapsed,degree_seconds


def setup_truth(db,queries,compiled,keys):
    # Cache exact filtered per-key counts by atom, avoiding repeated scans during
    # diagnostics. These oracle counts are not used to fit or select partitions.
    cache={};query_atoms=[];exact=[];start=time.perf_counter()
    ops={np.equal:'=',np.not_equal:'<>',np.greater:'>',np.greater_equal:'>=',np.less:'<',np.less_equal:'<='}
    for i,(q,c) in enumerate(zip(queries,compiled)):
        factors,doms,degrees=c;assert doms==['movie'];identifiers=[]
        for t,cols,axes,preds in factors:
            assert axes==[0] and len(cols)==1
            identifier=(t,cols[0],tuple((col,ops[op],float(value)) for col,op,value in preds))
            if identifier not in cache:
                where=' AND '.join(f'"{col}" {op} {value}' for col,op,value in identifier[2]) or 'TRUE'
                pairs=db.execute(f'SELECT {cols[0]}, COUNT(*) FROM {t} WHERE {where} GROUP BY {cols[0]}').fetchnumpy()
                key_values=pairs[cols[0]];counts=pairs['count_star()']
                vector=np.zeros(len(keys),np.float64);vector[np.searchsorted(keys,key_values)]=counts
                cache[identifier]=vector
            identifiers.append(identifier)
        product=np.ones(len(keys),np.float64)
        for identifier in identifiers:product*=cache[identifier]
        truth=float(product.sum());assert truth<2**53
        # Independent SQL join of grouped counts for every query.
        check=float(db.execute(ref.base.engine.grouped(q['encoded_sql'],'truth','')).fetchone()[0])
        assert check==truth,(i,truth,check)
        q['truth']=int(truth);query_atoms.append(identifiers);exact.append(truth)
        if i%10==0:print('truth',i,flush=True)
    (ROOT/'queries.json').write_text(json.dumps(queries,indent=2))
    return cache,query_atoms,time.perf_counter()-start


def main():
    db=connect();start=time.perf_counter()
    tables={t:db.execute('SELECT * FROM '+t).df() for t, in db.execute('SHOW TABLES').fetchall()}
    load_seconds=time.perf_counter()-start
    domains={'movie':[(t,'id' if t=='title' else 'movie_id') for t in sorted(tables)]}
    sqls=[q.strip()+';' for q in (ROOT.parent/'multidataset_study/job_light_queries.sql').read_text().split(';') if q.strip()]
    assert len(sqls)==70
    queries=[dict(query=i,encoded_sql=q,sql=q) for i,q in enumerate(sqls)]
    (ROOT/'workload.json').write_text(json.dumps(queries,indent=2))
    compiled=ref.base.compile_queries(queries,domains)
    start=time.perf_counter()
    union=' UNION '.join('SELECT '+c+' AS k FROM '+t for t,c in domains['movie'])
    keys=db.execute('SELECT k FROM ('+union+') ORDER BY k').fetchnumpy()['k']
    key_seconds=time.perf_counter()-start
    print('loaded',sum(len(df) for df in tables.values()),'rows;',len(keys),'keys',flush=True)
    cache,query_atoms,truth_seconds=setup_truth(db,queries,compiled,keys)
    # Direct raw COUNT(*) for representative queries with bounded outputs.
    for i in (0,35,69):
        assert int(db.execute(queries[i]['sql']).fetchone()[0])==queries[i]['truth']
    db.close()
    feat,feature_seconds,degree_seconds=features(tables,keys)
    feature_seconds+=key_seconds;degree_seconds+=key_seconds
    output=dict(dataset='full canonical IMDb; six projected JOB-light tables',table_rows={t:len(df) for t,df in tables.items()},
                key_count=len(keys),query_count=70,load_seconds=load_seconds,truth_seconds=truth_seconds,
                feature_seconds=feature_seconds,degree_seconds=degree_seconds,feature_dtype='float32',configs=[])
    # Sample once, identically for all partition methods. Rows remain float64.
    samples={}
    for seed in spec.SEEDS:
        start=time.perf_counter();samples[seed]=spec.sample(tables,8192,seed)
        output.setdefault('sampling_seconds',{})[seed]=time.perf_counter()-start
    # Release full source frames before fitting dense embeddings.
    del tables;gc.collect()
    for K in (32,64):
        start=time.perf_counter();maps,times=spec.build(feat,K)
        print('partition candidates',K,'seconds',time.perf_counter()-start,flush=True)
        for method,collection in maps.items():
            lab=collection['movie'];sizes={'movie':np.bincount(lab)}
            assert len(sizes['movie'])==K
            np.save(ROOT/f'{method}_{K}_labels.npy',lab)
            build=times[method]+(degree_seconds if method=='frequency' else feature_seconds)
            full_factors={identifier:np.bincount(lab,weights=v,minlength=K) for identifier,v in cache.items()}
            full_rows=[]
            for i,atoms in enumerate(query_atoms):
                joint=np.ones(K)
                for identifier in atoms:joint*=full_factors[identifier]
                estimate=float(np.sum(joint*sizes['movie'].astype(float)**(1-len(atoms))))
                truth=queries[i]['truth'];full_rows.append(dict(query=i,truth=truth,estimate=estimate,qerror=max(max(truth,1)/max(estimate,1),max(estimate,1)/max(truth,1))))
            output['configs'].append(dict(K=K,method=method,budget=None,seed=17,partition_seconds=build,rows=full_rows))
            for seed,source in samples.items():
                start=time.perf_counter();syn={t:dict(a) for t,a in source.items()}
                for t,key in domains['movie']:syn[t]['__b_'+key]=lab[np.searchsorted(keys,syn[t][key])]
                assignment=time.perf_counter()-start
                payload=len(keys)*12+K*8+sum(v.nbytes for a in syn.values() for v in a.values())
                rows=[];start=time.perf_counter()
                for i,c in enumerate(compiled):
                    estimate=ref.predict(c,syn,sizes);truth=queries[i]['truth']
                    rows.append(dict(query=i,truth=truth,estimate=estimate,qerror=max(max(truth,1)/max(estimate,1),max(estimate,1)/max(truth,1))))
                inference=time.perf_counter()-start
                if seed==17:
                    for i in (0,35,69):
                        assert np.isclose(ref.sql_check(compiled[i],syn,sizes),rows[i]['estimate'],rtol=1e-9,atol=1e-6)
                output['configs'].append(dict(K=K,method=method,budget=8192,seed=seed,payload_bytes=payload,
                    partition_seconds=build,sample_assignment_seconds=output['sampling_seconds'][seed]+assignment,
                    inference_seconds=inference,rows=rows))
            print(K,method,'full median',np.median([r['qerror'] for r in full_rows]),flush=True)
        for seed in spec.SEEDS:
            assert len({c['payload_bytes'] for c in output['configs'] if c['K']==K and c['budget']==8192 and c['seed']==seed})==1
        (ROOT/'results.json').write_text(json.dumps(output,indent=2))
    np.save(ROOT/'keys.npy',keys)
    summary=[];report=[]
    for K in (32,64):
        report.append(f'K={K}: method | sampled median/p95/max | full median/p95 | build seconds | sample+assign seconds | MiB | false zeros')
        for method in spec.METHODS:
            configs=[c for c in output['configs'] if c['K']==K and c['method']==method]
            full=next(c for c in configs if c['budget'] is None);sampled=[c for c in configs if c['budget'] is not None]
            rows=[r for c in sampled for r in c['rows']];q=[r['qerror'] for r in rows];fq=[r['qerror'] for r in full['rows']]
            item=dict(K=K,method=method,median=float(np.median(q)),p95=float(np.quantile(q,.95)),maximum=float(max(q)),
               full_median=float(np.median(fq)),full_p95=float(np.quantile(fq,.95)),partition_seconds=full['partition_seconds'],
               sample_assignment_seconds=float(np.median([c['sample_assignment_seconds'] for c in sampled])),payload_bytes=sampled[0]['payload_bytes'],
               false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in rows),
               per_seed=[dict(seed=c['seed'],median=float(np.median([r['qerror'] for r in c['rows']])),p95=float(np.quantile([r['qerror'] for r in c['rows']],.95))) for c in sampled])
            summary.append(item)
            report.append(f"{method} | {item['median']:.4f}/{item['p95']:.4f}/{item['maximum']:.2f} | {item['full_median']:.4f}/{item['full_p95']:.4f} | {item['partition_seconds']:.3f} | {item['sample_assignment_seconds']:.4f} | {item['payload_bytes']/2**20:.3f} | {item['false_zeros']}")
    (ROOT/'summary.json').write_text(json.dumps(summary,indent=2));(ROOT/'report.txt').write_text('\n'.join(report)+'\n');print('\n'.join(report))


if __name__=='__main__':main()
