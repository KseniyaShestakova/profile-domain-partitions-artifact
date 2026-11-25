"""Serial before/after full native preprocessing and unchanged inference checks."""
import ctypes
import gc
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path
from build_paths import executable
import benchmark_full_preprocessing as full
import numpy as np
import native_api as native

OUT=full.ROOT/'cpp/benchmarks/index_optimized'
OUT.mkdir(exist_ok=True)

def run(dataset, after_only=False):
    tables,domains,queries,compiled,*_=full.bench.study.load(dataset)
    training=full.training_filters(compiled,tables)
    print('LOAD',dataset,flush=True)
    results={'dataset':dataset,'runs':{},'seed':17,'K':64,'budget':8192}
    previous=json.loads((OUT/(dataset+'.json')).read_text()) if after_only else None
    if previous: results['runs']['before']=previous['runs']['before']
    with tempfile.TemporaryDirectory(prefix='cardest_index_') as tmp:
        source=Path(tmp)/'source.bin';full.write_source(source,tables,domains,training)
        outputs=[]
        for name,binary in [('before','/tmp/cardest_before_index_optimization'),('after',str(executable('cardest_preprocess_benchmark')))]:
            if after_only and name=='before':continue
            output=Path(tmp)/(name+'.bin')
            result=subprocess.run([binary,str(source),str(output),'3','17'],capture_output=True,text=True,check=True)
            results['runs'][name]=[json.loads(line) for line in result.stdout.splitlines()]
            outputs.append(output)
            print(name,dataset,results['runs'][name],flush=True)
        # Includes all keys, labels, sizes, typed sampled values, validity, weights and order.
        def digest(p):
            h=hashlib.sha256()
            with p.open('rb') as f:
                for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
            return h.hexdigest()
        assert digest(outputs[-1])==(previous['synopsis_sha256'] if previous else digest(outputs[0])),('synopsis mismatch',dataset)
        results['synopsis_sha256']=digest(outputs[-1]);results['bit_identical_synopsis']=True
        maps,sample=full.read_synopsis(outputs[-1])
    keys={d:a[0] for d,a in maps.items()};labels={d:a[1] for d,a in maps.items()};sizes={d:a[2] for d,a in maps.items()}
    for d,roles in domains.items():
        for t,c in roles:
            v=sample[t][c];valid=np.isfinite(v);b=np.full(len(v),-1,np.int32)
            b[valid]=labels[d][np.searchsorted(keys[d],v[valid])];sample[t]['__b_'+c]=b
    estimates=np.array([full.bench.ref.predict(q,sample,sizes) for q in compiled])
    # Prepared queries/cached blocks on both sides, no answer caching.
    py_times=[]
    for repeat in range(-1,7):
        times=[]
        for q in compiled:
            start=time.perf_counter();full.bench.ref.predict(q,sample,sizes);times.append(time.perf_counter()-start)
        if repeat>=0:py_times.append(times)
    paths=full.bench.write_fixture(sample,tables,keys,labels,compiled,estimates)
    current=native.lib
    libraries=[('after',current)]
    inference={}
    if after_only:
        inference['before']=previous['inference']['before']
    else:
        before=ctypes.CDLL('/tmp/cardest_before_index_optimization.dylib');before.ce_error.restype=ctypes.c_char_p
        for name,types in native.signatures.items():
            getattr(before,name).argtypes=types;getattr(before,name).restype=ctypes.c_int
        libraries.insert(0,('before',before))
    for name,lib in libraries:
        native.lib=lib
        actual,times,setup,cache=native.inference(*paths,len(compiled),7)
        assert np.allclose(estimates,actual,rtol=1e-8,atol=1e-6)
        inference[name]={'median_ms':float(np.median(np.median(times,axis=0))*1000),'setup_seconds':setup,'times':times.tolist()}
    native.lib=current
    results['inference']=inference
    results['inference']['python_median_ms']=float(np.median(np.median(py_times,axis=0))*1000)
    results['query_count']=len(compiled)
    results['medians']={name:{k:float(np.median([r[k] for r in runs if r['repeat']>=0])) for k in runs[-1] if k!='repeat'} for name,runs in results['runs'].items()}
    (OUT/(dataset+'.json')).write_text(json.dumps(results,indent=2))
    print('DONE',dataset,results['medians'], {k:v['median_ms'] for k,v in inference.items() if isinstance(v,dict)},flush=True)

if __name__=='__main__':
    import sys
    run(sys.argv[1], '--after-only' in sys.argv[2:])
