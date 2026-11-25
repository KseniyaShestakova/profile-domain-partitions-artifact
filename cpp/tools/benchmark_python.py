"""Same-host benchmark of prepared-query inference and preprocessing components."""
import os
for name in ['OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS']:
    os.environ[name] = '1'
import csv
import json
import sys
import time
import platform
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'reusable_ce'))
import experiment as e

OUT = ROOT / 'cpp/benchmarks'
FIX = ROOT / 'cpp/fixtures'

def partition(keys, frequency):
    order = np.argsort(-frequency, kind='stable')
    labels = np.empty(len(keys), np.int32)
    labels[order[:64]] = np.arange(64)
    tail = order[64:]
    labels[tail] = 64 + np.minimum(191, np.arange(len(tail)) * 192 // len(tail))
    sizes = np.bincount(labels, minlength=256).astype(float)
    return pd.Series(labels, index=keys), sizes

def main():
    OUT.mkdir(exist_ok=True)
    rows = json.loads((ROOT / 'real_ce_benchmark/results.json').read_text())['rows']
    configs = {c['seed']: c for c in json.loads((ROOT / 'small_scale_study/points.json').read_text())['configs']
               if c['K']==256 and c['budget']==8192 and c['kind']=='stratified_types'}
    compiled = [e.compile_query(row['sql']) for row in rows]
    start = time.perf_counter()
    tables, sizes, preparation = e.prepare()
    full_prepare = time.perf_counter() - start
    tables = {name: tables[name] for name in configs[17]['synopsis']['counts']}
    timings = []
    for seed in [17,29,43]:
        start = time.perf_counter()
        sample, _ = e.sample(tables,8192,'stratified_types',seed)
        timings.append([seed,-1,'python_sampling',0,time.perf_counter()-start,0])
        for i, query in enumerate(compiled):
            assert np.isclose(e.predict(query,sample,sizes)[0],configs[seed]['rows'][i]['estimate'],rtol=1e-8,atol=1e-6)
        rng = np.random.default_rng(20261030)
        for repeat in range(-2,11):
            for i in rng.permutation(len(rows)):
                start = time.perf_counter()
                value, _ = e.predict(compiled[i],sample,sizes)
                elapsed = time.perf_counter()-start
                if repeat>=0:
                    timings.append([seed,i,'total',repeat,elapsed,value])
        print('Python inference',seed,'complete',flush=True)
    # Frequency collection is timed separately; native code currently accepts
    # precomputed frequencies and has no corresponding ingestion implementation.
    with (FIX/'preprocessing.txt').open('w') as stream:
        stream.write('2\n')
        for d,(domain,columns) in enumerate([('u',e.bm.USER),('p',e.bm.POST)]):
            start = time.perf_counter()
            merged = np.concatenate([tables[t][c][np.isfinite(tables[t][c])] for t,cols in columns.items() for c in cols])
            keys, frequency = np.unique(merged,return_counts=True)
            timings.append([17,d,'frequency_collection',0,time.perf_counter()-start,len(keys)])
            for repeat in range(-1,7):
                start = time.perf_counter()
                mapping, block_sizes = partition(keys,frequency)
                elapsed = time.perf_counter()-start
                if repeat>=0: timings.append([17,d,'partition',repeat,elapsed,len(keys)])
            assert np.array_equal(block_sizes,sizes[domain])
            # Check assignments against those used in inference, not just sizes.
            for table,cols in columns.items():
                for column in cols:
                    valid=np.isfinite(tables[table][column])
                    assert np.array_equal(mapping.loc[tables[table][column][valid]].to_numpy(),tables[table]['__b_'+column][valid])
            stream.write(f'{len(keys)}\n')
            for key,freq,block in zip(keys,frequency,mapping.to_numpy()):
                stream.write(f'{int(key)} {freq} {block}\n')
        # Row IDs do not change selection: they are only copied after selection.
        augmented={t:dict(a,__row_id=np.arange(len(a['Id']),dtype=np.int64)) for t,a in tables.items()}
        fixed,_=e.sample(augmented,8192,'stratified_types',17)
        original,_=e.sample(tables,8192,'stratified_types',17)
        for t,a in original.items():
            for c,v in a.items():
                assert np.array_equal(v,fixed[t][c],equal_nan=True)
        stream.write(f'{len(tables)}\n')
        for t,(table,data) in enumerate(tables.items()):
            # Same columns as the existing Python synopsis, including block IDs.
            selected=fixed[table]['__row_id']
            weights=fixed[table]['__w']
            stream.write(f'{table} {len(data["Id"])} {len(data)} {len(selected)}\n')
            for column,values in data.items():
                dates=np.issubdtype(values.dtype,np.datetime64)
                integers=dates or np.issubdtype(values.dtype,np.integer)
                valid=~np.isnat(values) if dates else np.isfinite(values)
                numbers=values.astype('datetime64[us]').astype(np.int64) if dates else values
                numbers=np.where(valid,numbers,0).astype(np.int64 if integers else np.float64)
                numbers.tofile(FIX/f'{table}_{column}.bin')
                valid.astype(np.uint8).tofile(FIX/f'{table}_{column}.valid')
                stream.write(f'{column} {"I" if integers else "F"}\n')
            selected.astype(np.uint64).tofile(FIX/f'{table}_selected.bin')
            weights.tofile(FIX/f'{table}_weights.bin')
            key=next((c for c in data if c.startswith('__b_') and e.bm.DOM[(table.lower(),c[4:].lower())]=='u'),next(c for c in data if c.startswith('__b_')))
            strata=data[key].astype(np.int64)
            category=next((c for c in ['PostHistoryTypeId','VoteTypeId','PostTypeId','LinkTypeId'] if c in data),None)
            if category:
                _,labels=np.unique(data[category],return_inverse=True)
                strata=(strata+1)*(int(labels.max())+1)+labels
            strata.tofile(FIX/f'{table}_strata.bin')
            for repeat in range(-1,7):
                start=time.perf_counter()
                gathered={c:np.ascontiguousarray(v[selected]) for c,v in data.items()}
                gathered['__w']=weights.copy()
                elapsed=time.perf_counter()-start
                if repeat>=0: timings.append([17,t,'fixed_row_gather',repeat,elapsed,len(selected)])
    for repeat in range(-1,7):
        start=time.perf_counter()
        e.sample(tables,8192,'stratified_types',17)
        elapsed=time.perf_counter()-start
        if repeat>=0: timings.append([17,-1,'python_sampling_repeated',repeat,elapsed,0])
    with (OUT/'python.csv').open('w') as stream:
        writer=csv.writer(stream)
        writer.writerow(['seed','query','stage','repeat','seconds','value'])
        writer.writerows(timings)
    (OUT/'environment.json').write_text(json.dumps(dict(platform=platform.platform(),python=sys.version,numpy=np.__version__,pandas=pd.__version__,full_python_prepare_seconds=full_prepare,python_prepare_details=preparation,
        protocol='Prepared-query inference; 2 warmups + 11 timed passes; randomized query order. Preprocessing stages: 1 warmup + 7 repeats. Processes run serially. Same existing STATS fixtures.'),indent=2))

if __name__=='__main__': main()
