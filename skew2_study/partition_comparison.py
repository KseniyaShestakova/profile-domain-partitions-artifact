"""Fresh eleven-strategy Table 4 protocol on the fixed SKEW dataset."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
HERE=Path(__file__).resolve().parent
OUT=HERE/'partitions_20261126'
DATA=ROOT/'datasets/SKEW'
ACK=ROOT/'full_scale_benchmark/results/skew_partitions_coordination_20261126.json'
STRATEGIES=['degree_preserved','frequency','serial_voptimal','end_biased','compressed','maxdiff',
            'factorjoin_greedy','characteristic_sets','sumrdf_typed','mhist_profile','stholes_profile']


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def save(path,value):
    path=Path(path);temporary=path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temporary.replace(path)
def held():
    value=read(ACK);assert value['status']=='held_at_safe_boundary',value
    return value


def worker(strategy):
    held()
    import ctypes as C
    import math
    import time
    sys.path[:0]=[str(HERE),str(ROOT/'full_scale_benchmark')]
    import data
    from common import full,sql,query_text,qerror
    from adapters.local import Ours
    from historical_partition_conditional import NAMES
    from build_paths import executable,native_library
    from conditional_reference import read_packed,verify_summaries,HybridReference
    import native_api as native
    import duckdb
    import numpy as np
    import pandas as pd
    directory=OUT/strategy;directory.mkdir(exist_ok=False)
    path=directory/'result.json';manifest=read(DATA/'manifest.json')
    budget_source=ROOT/'skew2_study/results_20261126/seed17_rho0.95_beta0.5/spectral_block/attempt01/result.json'
    budget=read(budget_source)['metrics']['transport_state_bytes']
    record=dict(dataset='SKEW',strategy=strategy,name=NAMES[strategy].replace('Ours: frequency','frequency'),
        status='building',rows=[],manifest_sha256=sha(DATA/'manifest.json'),driver_sha256=sha(__file__),
        configuration=dict(block_cap=64,rows_per_table=8192,seed=17,sampling='conditional_budget',
            synopsis_budget_bytes=budget,ce_repeats=7,warmups=2,build_repeats=2),
        budget_source=str(budget_source),budget_source_sha256=sha(budget_source),neighbor_hold=held(),
        native_library_sha256=sha(native_library()),preprocess_binary_sha256=sha(executable('cardest_preprocess_benchmark')))
    save(path,record);model=None
    try:
        tables={}
        for t,meta in manifest['tables'].items():
            assert sha(DATA/meta['path'])==meta['csv_sha256']
            frame=pd.read_csv(DATA/meta['path'],dtype=np.int64)
            assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==meta['array_sha256']
            tables[t]=frame
        domains={'key':[(t,'k') for t in tables]};queries=[data.ir(q) for q in data.queries()]
        assert len(queries)==64
        for query,row in zip(queries,manifest['rows']):assert sql(query)==row['sql']
        model=Ours(tables,domains,{},directory,dict(seed=17,rows_per_table=8192,partition_strategy=strategy,
            sampling_strategy='conditional_budget',synopsis_budget_bytes=budget,preprocess_repeats=2))
        record['metrics']=model.metrics;record['native_builds']=model.metrics['preprocessing_stages']
        assert len(record['native_builds'])==3
        # Untimed full-map construction validates deterministic partition fitting.
        full_path=directory/'partition_reference.bin'
        command=[str(executable('cardest_preprocess_benchmark')),str(directory/'source.bin'),str(full_path),
                 '0','17',strategy,'block','8192']
        with (directory/'partition_reference.log').open('w') as log:
            subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
        full_maps,_=full.read_synopsis(full_path);maps,sample=read_packed(directory/'synopsis.bin')
        for domain,(keys,labels,sizes) in maps.items():
            old=full_maps[domain];positions=np.searchsorted(old[0],keys)
            np.testing.assert_array_equal(keys,old[0][positions]);np.testing.assert_array_equal(labels,old[1][positions])
            np.testing.assert_array_equal(sizes,old[2]);assert len(sizes)<=64 and int(sizes.sum())==2048
        record['same_fitted_partition']=True
        with duckdb.connect() as db:
            db.execute('SET threads=1')
            for t,frame in tables.items():db.register(t,frame)
            summaries,evidence=verify_summaries(db,Path(str(directory/'synopsis.bin')+'.counts'),full_maps)
        record['summary_sql_validation']=evidence
        reference=HybridReference(maps,sample,summaries,domains)
        record['status']='estimating';save(path,record)
        for index,(query,old) in enumerate(zip(queries,manifest['rows'])):
            result=C.c_double();cache=C.c_size_t()
            for _ in range(2):native.call('ce_session_estimate',model.handle,query_text(query).encode(),C.byref(result),C.byref(cache))
            times=[];values=[]
            for _ in range(7):
                start=time.perf_counter_ns()
                native.call('ce_session_estimate',model.handle,query_text(query).encode(),C.byref(result),C.byref(cache))
                times.append((time.perf_counter_ns()-start)/1e9);values.append(result.value)
            expected,covered=reference.estimate(query);coverage=model.summary_coverage(query)
            assert coverage['summary_atoms']==covered
            assert all(math.isfinite(value) and value>=0 and math.isclose(value,expected,rel_tol=1e-8,abs_tol=1e-6) for value in values)
            record['rows'].append(dict(index=index,sql=old['sql'],truth=old['truth'],family=old['family'],
                estimate=result.value,qerror=qerror(result.value,old['truth']),ce_seconds=times,
                repeated_values=values,reference_estimate=expected,reference_verified=True,conditional_coverage=coverage,error=None))
            save(path,record)
        files=[directory/'synopsis.bin',Path(str(directory/'synopsis.bin')+'.counts')]
        record['state_files']={str(p):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in files}
        record['synopsis_bytes']=sum(p.stat().st_size for p in files);assert record['synopsis_bytes']<=budget
        record['blocks']={d:len(a[2]) for d,a in maps.items()}
        record['status']='complete'
    except BaseException:
        import traceback
        record.update(status='failed',error=traceback.format_exc())
    finally:
        if model is not None:model.close()
        save(path,record)
    print(strategy,record['status'],record.get('error',''),flush=True)
    return 0 if record['status']=='complete' else 1


def coordinate():
    held();OUT.mkdir(exist_ok=True)
    save(OUT/'coordination.json',held())
    frozen=read(ROOT/'full_scale_benchmark/results/historical_partitions_conditional_20261124/stats/degree_preserved/result.json')['environment']
    implementation=OUT/'implementation';implementation.mkdir(exist_ok=True)
    for name,key in [('libcardest_native.dylib','native_library_sha256'),('cardest_preprocess_benchmark','preprocess_binary_sha256')]:
        original=Path(frozen['build_directory'])/name;assert sha(original)==frozen[key]
        target=implementation/name
        if not target.exists():shutil.copy2(original,target)
        assert sha(target)==frozen[key]
    save(implementation/'provenance.json',frozen)
    for strategy in STRATEGIES:
        held();path=OUT/strategy/'result.json'
        if path.exists():
            record=read(path);assert record['status']=='complete' and record['driver_sha256']==sha(__file__)
            continue
        print('RUN',strategy,flush=True)
        with (OUT/(strategy+'.log')).open('w') as log:
            subprocess.run([sys.executable,str(Path(__file__)),'--strategy',strategy],cwd=ROOT,
                stdout=log,stderr=subprocess.STDOUT,check=True,timeout=600,
                env=dict(os.environ,CARDEST_BUILD_DIR=str(implementation),PYTHONHASHSEED='0',
                         PYTHONPYCACHEPREFIX='/tmp/skew_partitions_pycache',OMP_NUM_THREADS='1',
                         OPENBLAS_NUM_THREADS='1',VECLIB_MAXIMUM_THREADS='1',MKL_NUM_THREADS='1'))
    from partition_reporting import report
    report(OUT)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--strategy',choices=STRATEGIES);args=p.parse_args()
    if args.strategy:raise SystemExit(worker(args.strategy))
    coordinate()
