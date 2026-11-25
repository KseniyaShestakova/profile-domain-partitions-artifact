"""Matched 32,768-row sensitivity study; reuse fitted maps, never refit on answers."""
import json,time,importlib.util,os
from pathlib import Path
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):os.environ[key]='1'
import numpy as np
module_spec=importlib.util.spec_from_file_location('full_imdb_study',Path(__file__).with_name('run.py'))
study=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(study)

root=study.ROOT;db=study.connect();start=time.perf_counter()
tables={t:db.execute('SELECT * FROM '+t).df() for t, in db.execute('SHOW TABLES').fetchall()};db.close()
load_seconds=time.perf_counter()-start
queries=json.loads((root/'queries.json').read_text());keys=np.load(root/'keys.npy')
domains={'movie':[(t,'id' if t=='title' else 'movie_id') for t in sorted(tables)]}
compiled=study.ref.base.compile_queries(queries,domains)
previous=json.loads((root/'results.json').read_text())
rows_out=[];samples={};sample_times={}
for seed in study.spec.SEEDS:
    start=time.perf_counter();samples[seed]=study.spec.sample(tables,32768,seed);sample_times[seed]=time.perf_counter()-start
del tables
for K in (32,64):
    for method in study.spec.METHODS:
        labels=np.load(root/f'{method}_{K}_labels.npy');sizes={'movie':np.bincount(labels)}
        prep=next(c['partition_seconds'] for c in previous['configs'] if c['K']==K and c['method']==method)
        for seed,source in samples.items():
            start=time.perf_counter();syn={t:dict(a) for t,a in source.items()}
            for t,key in domains['movie']:syn[t]['__b_'+key]=labels[np.searchsorted(keys,syn[t][key])]
            assignment=time.perf_counter()-start
            payload=len(keys)*12+K*8+sum(v.nbytes for a in syn.values() for v in a.values())
            rows=[]
            for i,c in enumerate(compiled):
                estimate=study.ref.predict(c,syn,sizes);truth=queries[i]['truth']
                rows.append(dict(query=i,truth=truth,estimate=estimate,qerror=max(max(truth,1)/max(estimate,1),max(estimate,1)/max(truth,1))))
            if seed==17:
                for i in (0,35,69):assert np.isclose(study.ref.sql_check(compiled[i],syn,sizes),rows[i]['estimate'],rtol=1e-9,atol=1e-6)
            rows_out.append(dict(K=K,method=method,seed=seed,budget=32768,payload_bytes=payload,
                partition_seconds=prep,sample_assignment_seconds=sample_times[seed]+assignment,rows=rows))
        print(K,method,flush=True)
for K in (32,64):
    for seed in study.spec.SEEDS:assert len({c['payload_bytes'] for c in rows_out if c['K']==K and c['seed']==seed})==1
(root/'larger_results.json').write_text(json.dumps(dict(load_seconds=load_seconds,configs=rows_out),indent=2))
summary=[];report=[]
for K in (32,64):
    report.append(f'K={K}: method | median/p95/max | false zeros / 420 | MiB | sample+assign seconds')
    for method in study.spec.METHODS:
        cs=[c for c in rows_out if c['K']==K and c['method']==method];rows=[r for c in cs for r in c['rows']];q=[r['qerror'] for r in rows]
        item=dict(K=K,method=method,median=float(np.median(q)),p95=float(np.quantile(q,.95)),maximum=float(max(q)),
                  false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in rows),payload_bytes=cs[0]['payload_bytes'],
                  sample_assignment_seconds=float(np.median([c['sample_assignment_seconds'] for c in cs])),
                  per_seed=[dict(seed=c['seed'],median=float(np.median([r['qerror'] for r in c['rows']])),p95=float(np.quantile([r['qerror'] for r in c['rows']],.95))) for c in cs])
        summary.append(item);report.append(f"{method} | {item['median']:.4f}/{item['p95']:.4f}/{item['maximum']:.2f} | {item['false_zeros']} | {item['payload_bytes']/2**20:.3f} | {item['sample_assignment_seconds']:.4f}")
(root/'larger_summary.json').write_text(json.dumps(summary,indent=2));(root/'larger_report.txt').write_text('\n'.join(report)+'\n');print('\n'.join(report))
