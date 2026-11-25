"""Replay original sklearn partitions AND original NumPy samples, unchanged."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[key]='1'
import sys,json,gc
import numpy as np
import advanced_benchmark as bench
import native_api as native

def run(name):
    tables,domains,queries,compiled,keys,maps,_=bench.study.load(name)
    _,workload,_=bench.study.context_codes(tables,domains,compiled)
    partition='degree_preserved';maps=maps[partition]
    sizes={d:np.bincount(v) for d,v in maps.items()}
    arrays={t:{c:df[c].to_numpy() for c in df} for t,df in tables.items()}
    for d,roles in domains.items():
        for t,c in roles:
            v=arrays[t][c];valid=np.isfinite(v);labels=np.full(len(v),-1,np.int32)
            labels[valid]=maps[d][np.searchsorted(keys[d],v[valid])];arrays[t]['__b_'+c]=labels
    plans={}
    for t,a in arrays.items():
        plans[t]=None if len(tables[t])<=8192 else bench.study.group_plan([a[c] for c in a if c.startswith('__b_')],workload[t],8192)
    rng=np.random.default_rng(17)
    sample={t:bench.study.draw(arrays[t],plans[t],8192,rng) for t in sorted(arrays)}
    old=json.loads((bench.ROOT/'sampling_study'/f'{name}.json').read_text())
    original=next(c for c in old['configs'] if c['partition']==partition and c['strategy']=='workload_block' and c['seed']==17 and c['budget']==8192)
    expected=np.array([r['estimate'] for r in original['rows']])
    py=np.array([bench.ref.predict(c,sample,sizes) for c in compiled])
    assert np.allclose(py,expected,rtol=1e-10,atol=1e-6),(name,'historical Python reproduction')
    paths=bench.write_fixture(sample,tables,keys,maps,compiled,expected)
    actual,_,_,_=native.inference(*paths,len(compiled),1)
    assert np.allclose(actual,expected,rtol=1e-8,atol=1e-6),(name,'historical native parity')
    return dict(dataset=name,comparisons=len(expected),passed=True,
                max_relative_difference=float(np.max(abs(actual-expected)/np.maximum(1,abs(expected)))))

if __name__=='__main__':
    results=[]
    for name in sys.argv[1:] or ['stats','financial','imdb_1pct','tpch_0.1','tpcds','imdb_full']:
        result=run(name);results.append(result);gc.collect();print(result,flush=True)
        (bench.OUT/'historical_replay.json').write_text(json.dumps(results,indent=2))
