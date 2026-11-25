"""Fixed-row-budget sampling comparison with existing partitions and workloads."""
import os
for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):os.environ[name]='1'
import sys,json,time,select,importlib.util,gc
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent;PROJECT=ROOT.parent
sys.path.append(str(PROJECT/'partition_search'))
import real_objectives as ref
import spectral_adjustments as spec
PARTITIONS=('frequency','degree_preserved','degree_heavy')
STRATEGIES=('uniform','block','block_attribute','workload_block')
SEEDS=(17,29,43,59,71,89)


def module(name,path):
    description=importlib.util.spec_from_file_location(name,PROJECT/path)
    value=importlib.util.module_from_spec(description);description.loader.exec_module(value);return value


def load(name):
    if name in ('stats','imdb_1pct','tpch_0.1','tpch_0.01'):
        tables,domains,queries,compiled=ref.load(name)
        path=PROJECT/'partition_search/spectral_adjustments'/f'{name}_maps.npz'
        if path.exists():
            archive=np.load(path)
            keys={d:archive[d+'_keys'] for d in domains}
            maps={p:{d:archive[f'64_{p}_{d}'] for d in domains} for p in PARTITIONS}
        else:
            feat,_=ref.features(tables,domains);allmaps,_=spec.build(feat,64)
            keys={d:v[0] for d,v in feat.items()};maps={p:allmaps[p] for p in PARTITIONS}
            np.savez_compressed(ROOT/(name+'_maps.npz'),**{d+'_keys':v for d,v in keys.items()},
                               **{p+'_'+d:v for p,m in maps.items() for d,v in m.items()})
        previous=PROJECT/'partition_search/spectral_adjustments'/f'{name}.json'
    elif name in ('financial','tpcds'):
        folder='financial_study' if name=='financial' else 'tpcds_study'
        source=module(name+'_source',folder+'/run.py');raw,tables,_=source.load();del raw
        domains=source.DOMAINS;queries=json.loads((PROJECT/folder/'queries.json').read_text())
        compiled=ref.base.compile_queries(queries,domains)
        archive=np.load(PROJECT/folder/'partitions.npz');keys={d:archive[d+'_keys'] for d in domains}
        maps={p:{d:archive[f'64_{p}_{d}'] for d in domains} for p in PARTITIONS}
        previous=PROJECT/folder/'results.json'
    else:
        source=module('full_source','imdb_full_study/run.py');db=source.connect()
        tables={t:db.execute('SELECT * FROM '+t).df() for t, in db.execute('SHOW TABLES').fetchall()};db.close()
        domains={'movie':[(t,'id' if t=='title' else 'movie_id') for t in sorted(tables)]}
        queries=json.loads((PROJECT/'imdb_full_study/queries.json').read_text())
        compiled=ref.base.compile_queries(queries,domains)
        keys={'movie':np.load(PROJECT/'imdb_full_study/keys.npy')}
        maps={p:{'movie':np.load(PROJECT/'imdb_full_study'/f'{p}_64_labels.npy')} for p in PARTITIONS}
        previous=PROJECT/'imdb_full_study/results.json'
    old=json.loads(previous.read_text())['configs'] if previous.exists() else []
    if name=='imdb_full':old+=json.loads((PROJECT/'imdb_full_study/larger_results.json').read_text())['configs']
    return tables,domains,queries,compiled,keys,maps,old


def allocate(counts,budget):
    """At least one per stratum, then capped sqrt(population) allocation."""
    assert len(counts)<=budget<=counts.sum()
    take=np.ones(len(counts),dtype=np.int64)
    while take.sum()<budget:
        remaining=budget-int(take.sum());capacity=counts-take;active=capacity>0
        weights=np.sqrt(counts)*active
        ideal=remaining*weights/weights.sum()
        added=np.minimum(capacity,np.floor(ideal).astype(np.int64))
        if added.sum()==0:
            order=np.argsort(-np.where(active,ideal,-1),kind='stable')
            added[order[:remaining]]=1
        take+=added
    assert take.sum()==budget and np.all(take<=counts) and np.all(take>0)
    return take


def context_codes(tables,domains,compiled):
    joincols={t:set() for t in tables}
    for columns in domains.values():
        for t,c in columns:joincols[t].add(c)
    categories={};workload={};metadata={};training={t:[] for t in tables};seen={t:set() for t in tables}
    # Even-indexed query conjunctions only; odd queries are evaluation holdouts.
    for qi,(factors,_,_) in enumerate(compiled):
        if qi%2:continue
        for t,cols,axes,preds in factors:
            identity=tuple((c,op.__name__,str(v)) for c,op,v in preds)
            if preds and identity not in seen[t] and len(training[t])<24:
                training[t].append(preds);seen[t].add(identity)
    for t,df in tables.items():
        n=len(df);choices=[]
        for c in df:
            if c in joincols[t]:continue
            unique=int(df[c].nunique(dropna=True))
            if unique>1:choices.append((unique,c))
        low=[x for x in choices if x[0]<=256]
        chosen=max(low) if low else (max(choices) if choices else None)
        if chosen:
            cardinality,c=chosen;v=df[c].to_numpy();valid=np.isfinite(v)
            if cardinality<=256:
                _,codes=np.unique(v,return_inverse=True)
                description='exact values, NULL separate'
            else:
                edges=np.unique(np.quantile(v[valid],np.linspace(0,1,9)[1:-1]))
                codes=np.searchsorted(edges,v);codes[~valid]=len(edges)+1
                description='eight quantile bins, NULL separate'
            categories[t]=codes.astype(np.int32)
        else:c=None;description='no non-key attribute';categories[t]=np.zeros(n,np.int32)
        signature=np.zeros(n,np.int64)
        for bit,preds in enumerate(training[t]):
            mask=np.ones(n,bool)
            for col,op,value in preds:mask&=op(df[col].to_numpy(),value)
            signature|=mask.astype(np.int64)<<bit
        _,signature=np.unique(signature,return_inverse=True);workload[t]=signature.astype(np.int32)
        metadata[t]=dict(attribute=c,attribute_encoding=description,attribute_groups=int(categories[t].max())+1,
                         training_conjunctions=len(training[t]),signature_groups=int(workload[t].max())+1,
                         predicate_signatures=sorted([list(x) for x in seen[t]]))
    return categories,workload,metadata


def group_plan(blocks,context,budget):
    # Coarsen only the sampling strata, never the estimator's retained partition.
    shift=0;limit=max(1,budget//2);context=context.astype(np.int64,copy=False)
    context_groups=int(context.max())+1
    while True:
        codes=context.copy()
        for b in blocks:
            coarse=(b.astype(np.int64)+1)//(2**shift)
            codes=codes*(int(coarse.max())+1)+coarse
        _,labels,counts=np.unique(codes,return_inverse=True,return_counts=True)
        if len(counts)<=limit:break
        shift+=1
        if shift>8:
            # Rare fallback: bounded hash merging of predicate/context groups.
            context=context%limit;blocks=[]
    order=np.argsort(labels,kind='stable');offsets=np.r_[0,np.cumsum(counts)]
    take=allocate(counts,budget)
    return dict(order=order,counts=counts,offsets=offsets,take=take,
                strata=len(counts),block_coarsening_shift=shift,context_groups=context_groups)


def draw(a,plan,budget,rng):
    n=len(next(iter(a.values())));take=min(budget,n)
    if take==n:idx=np.arange(n);weights=np.ones(n)
    elif plan is None:
        idx=rng.choice(n,take,replace=False);weights=np.full(take,n/take)
    else:
        chunks=[];ws=[]
        for g,(count,k) in enumerate(zip(plan['counts'],plan['take'])):
            start=plan['offsets'][g]
            positions=np.arange(count) if k==count else rng.choice(count,int(k),replace=False)
            chunks.append(plan['order'][start+positions]);ws.append(np.full(k,count/k))
        idx=np.concatenate(chunks);weights=np.concatenate(ws)
    assert len(idx)==take
    out={c:np.ascontiguousarray(v[idx]) for c,v in a.items()};out['__w']=weights
    assert np.isclose(weights.sum(),n,rtol=1e-12)
    return out


def local_miss(compiled,syn):
    for t,keys,axes,preds in compiled[0]:
        a=syn[t];mask=np.ones(len(a['__w']),bool)
        for c,op,v in preds:mask&=op(a[c],v)
        if not mask.any():return True
    return False


def query_coverage(compiled,metadata):
    covered=[]
    for factors,_,_ in compiled:
        known=True
        for table,keys,axes,preds in factors:
            if not preds:continue
            identity=tuple((c,op.__name__,str(v)) for c,op,v in preds)
            seen={tuple(tuple(x) for x in identity) for identity in metadata[table]['predicate_signatures']}
            known &= identity in seen
        covered.append(bool(known))
    return covered


def test_allocator():
    rng=np.random.default_rng(11)
    for _ in range(100):
        counts=rng.integers(1,1000,size=rng.integers(1,100));budget=int(rng.integers(len(counts),counts.sum()+1))
        take=allocate(counts,budget);assert take.sum()==budget and np.all(take<=counts)
    # Census strata must be exact, regardless of their unequal populations.
    a={'x':np.arange(20,dtype=float)};plan=group_plan([np.arange(20)%3],np.zeros(20,int),20)
    sample=draw(a,plan,20,np.random.default_rng(0));assert np.array_equal(sample['x'],a['x'])


def run(name):
    start=time.perf_counter();tables,domains,queries,compiled,keys,maps,old=load(name);load_seconds=time.perf_counter()-start
    budgets=(8192,32768) if name=='imdb_full' else (8192,)
    start=time.perf_counter();categories,workload,metadata=context_codes(tables,domains,compiled);context_seconds=time.perf_counter()-start
    result=dict(dataset=name,query_count=len(queries),load_seconds=load_seconds,context_seconds=context_seconds,
                fitting='workload_block uses even-indexed local conjunctions only, at most 24 per table',contexts=metadata,
                query_filter_coverage=query_coverage(compiled,metadata),configs=[])
    for partition in PARTITIONS:
        start=time.perf_counter();arrays={t:{c:df[c].to_numpy() for c in df} for t,df in tables.items()};sizes={d:np.bincount(v) for d,v in maps[partition].items()}
        for d,columns in domains.items():
            for t,c in columns:
                values=arrays[t][c];valid=np.isfinite(values);labels=np.full(len(values),-1,np.int32)
                labels[valid]=maps[partition][d][np.searchsorted(keys[d],values[valid])];arrays[t]['__b_'+c]=labels
        assignment_seconds=time.perf_counter()-start
        mapbytes=sum(12*len(keys[d])+8*len(sizes[d]) for d in keys)
        for budget in budgets:
            for strategy in STRATEGIES:
                start=time.perf_counter();plans={}
                for t,a in arrays.items():
                    n=len(next(iter(a.values())))
                    if strategy=='uniform' or n<=budget:plans[t]=None;continue
                    blocks=[a[c] for c in a if c.startswith('__b_')]
                    context=categories[t] if strategy=='block_attribute' else workload[t] if strategy=='workload_block' else np.zeros(n,np.int32)
                    plans[t]=group_plan(blocks,context,budget)
                plan_seconds=time.perf_counter()-start
                planmeta={t:{k:int(p[k]) for k in ('strata','block_coarsening_shift','context_groups')} for t,p in plans.items() if p is not None}
                for seed in SEEDS:
                    start=time.perf_counter();rng=np.random.default_rng(seed)
                    syn={t:draw(arrays[t],plans[t],budget,rng) for t in sorted(arrays)}
                    draw_seconds=time.perf_counter()-start
                    payload=mapbytes+sum(v.nbytes for a in syn.values() for v in a.values())
                    rows=[]
                    for i,(q,c) in enumerate(zip(queries,compiled)):
                        estimate=ref.predict(c,syn,sizes);truth=q['truth']
                        rows.append(dict(query=i,split='train' if i%2==0 else 'heldout',truth=truth,estimate=estimate,
                            qerror=max(max(truth,1)/max(estimate,1),max(estimate,1)/max(truth,1)),local_filter_miss=local_miss(c,syn)))
                    if strategy=='uniform':
                        candidates=[c for c in old if c['K']==64 and c['method']==partition and c['budget']==budget and c['seed']==seed]
                        if candidates:
                            previous=candidates[0];assert previous['payload_bytes']==payload
                            assert np.allclose([r['estimate'] for r in rows],[r['estimate'] for r in previous['rows']],rtol=1e-10,atol=1e-6),(name,partition,seed)
                    if seed==17:
                        for i in (0,len(queries)//2,len(queries)-1):
                            assert np.isclose(ref.sql_check(compiled[i],syn,sizes),rows[i]['estimate'],rtol=1e-9,atol=1e-6)
                    result['configs'].append(dict(partition=partition,strategy=strategy,budget=budget,seed=seed,payload_bytes=payload,
                       full_row_block_assignment_seconds=assignment_seconds,plan_seconds=plan_seconds,draw_seconds=draw_seconds,
                       plans=planmeta,rows=rows))
                print(name,partition,budget,strategy,flush=True)
                del plans;gc.collect()
            subset=[c for c in result['configs'] if c['budget']==budget]
            assert len({c['payload_bytes'] for c in subset})==1
            (ROOT/(name+'.json')).write_text(json.dumps(result,indent=2))
        del arrays;gc.collect()
    summarize(name)


def summarize(name):
    result=json.loads((ROOT/(name+'.json')).read_text());summary=[];lines=[]
    for budget in sorted({c['budget'] for c in result['configs']}):
        lines.append(f'{name}, rows/table {budget}: partition | sampling | all median/p95 | heldout median/p95 | false zeros/local misses | MiB | plan/draw sec')
        for partition in PARTITIONS:
            for strategy in STRATEGIES:
                cs=[c for c in result['configs'] if c['partition']==partition and c['strategy']==strategy and c['budget']==budget]
                rows=[r for c in cs for r in c['rows']];q=[r['qerror'] for r in rows];held=[r['qerror'] for r in rows if r['split']=='heldout']
                item=dict(dataset=name,budget=budget,partition=partition,strategy=strategy,median=float(np.median(q)),p95=float(np.quantile(q,.95)),
                   heldout_median=float(np.median(held)),heldout_p95=float(np.quantile(held,.95)),
                   false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in rows),local_misses=sum(r['local_filter_miss'] and r['truth']>0 for r in rows),
                   payload_bytes=cs[0]['payload_bytes'],plan_seconds=cs[0]['plan_seconds'],draw_seconds=float(np.median([c['draw_seconds'] for c in cs])),
                   cases=len(rows),per_seed=[dict(seed=c['seed'],median=float(np.median([r['qerror'] for r in c['rows']])),p95=float(np.quantile([r['qerror'] for r in c['rows']],.95))) for c in cs])
                summary.append(item);lines.append(f"{partition} | {strategy} | {item['median']:.4f}/{item['p95']:.4f} | {item['heldout_median']:.4f}/{item['heldout_p95']:.4f} | {item['false_zeros']}/{item['local_misses']} | {item['payload_bytes']/2**20:.3f} | {item['plan_seconds']:.3f}/{item['draw_seconds']:.3f}")
                if 'query_filter_coverage' in result:
                    novel=[r['qerror'] for r in rows if r['split']=='heldout' and not result['query_filter_coverage'][r['query']]]
                    item['heldout_new_conjunction_cases']=len(novel)
                    if novel:
                        item['heldout_new_conjunction_median']=float(np.median(novel))
                        item['heldout_new_conjunction_p95']=float(np.quantile(novel,.95))
    (ROOT/(name+'_summary.json')).write_text(json.dumps(summary,indent=2));(ROOT/(name+'_report.txt')).write_text('\n'.join(lines)+'\n');print('\n'.join(lines))


if __name__=='__main__':
    test_allocator()
    for name in sys.argv[1:] or ('imdb_full','stats','imdb_1pct','tpch_0.1','tpch_0.01','financial','tpcds'):run(name)
