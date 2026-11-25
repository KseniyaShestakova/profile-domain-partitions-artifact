"""Frozen historical partitions, with exact filtered joint block factors.

Run serially through reproduction/benchmark_exclusive.py. This is an oracle
diagnostic, not a bounded-size synopsis or a deployable CE timing comparison.
"""
import argparse
import ctypes as C
import hashlib
import json
import math
import platform
import subprocess
import sys
import time
from pathlib import Path
import numpy as np
import pandas as pd
import duckdb
from common import ROOT, DATASETS, QUERY_COUNTS, full, qerror, sql, OPS, quote

sys.path.insert(0,str(ROOT/'full_scale_benchmark/reproduction'))
from conditional_reference import read_packed

STRATEGIES=['degree_preserved','spectral','frequency','serial_voptimal','end_biased',
    'compressed','maxdiff','factorjoin_greedy','characteristic_sets','sumrdf_typed',
    'mhist_profile','stholes_profile']
PRIOR=ROOT/'full_scale_benchmark/results/historical_partitions_conditional_20261124'
MAPS=ROOT/'full_scale_benchmark/results/historical_partitions_optimized_20261124'
LIB=ROOT/'cpp/build-exact-counts/libcardest_exact.dylib'

def sha(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()

def save(p,value):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');tmp.replace(p)

def metrics(a):
    return dict(mean=float(np.mean(a)),median=float(np.median(a)),
        p95=float(np.quantile(a,.95)),p99=float(np.quantile(a,.99)))

class NativeFactors:
    def __init__(self):
        self.lib=C.CDLL(str(LIB));P=C.c_void_p;S=C.c_size_t
        self.lib.exact_prepare.argtypes=[S,P,P,P,P,P,P,C.POINTER(P)]
        self.lib.exact_evaluate.argtypes=[P,C.POINTER(C.c_double)]
        self.lib.exact_close.argtypes=[P];self.lib.exact_error.restype=C.c_char_p
    def check(self,status):
        if status:raise RuntimeError(self.lib.exact_error().decode())
    def estimate(self,factors,repeats=7):
        scopes=[0];variables=[];entries=[0];key_offsets=[0];keys=[];values=[]
        for axes,a in factors:
            axes=list(axes);a=np.asarray(a);nz=np.flatnonzero(a.reshape(-1))
            coords=np.array(np.unravel_index(nz,a.shape)).T if axes else np.empty((len(nz),0),np.int64)
            variables.extend(axes);scopes.append(len(variables))
            keys.extend(coords.reshape(-1));key_offsets.append(len(keys))
            values.extend(a.reshape(-1)[nz]);entries.append(len(values))
        arrays=[np.ascontiguousarray(x,dtype=d) for x,d in ((scopes,np.uint64),(variables,np.uint64),
            (entries,np.uint64),(key_offsets,np.uint64),(keys,np.int64),(values,float))]
        handle=C.c_void_p();result=C.c_double();times=[]
        start=time.perf_counter_ns()
        self.check(self.lib.exact_prepare(len(factors),*[a.ctypes.data_as(C.c_void_p) for a in arrays],C.byref(handle)))
        preparation=(time.perf_counter_ns()-start)*1e-9
        try:
            for _ in range(2):self.check(self.lib.exact_evaluate(handle,C.byref(result)))
            for _ in range(repeats):
                start=time.perf_counter_ns();self.check(self.lib.exact_evaluate(handle,C.byref(result)))
                times.append((time.perf_counter_ns()-start)*1e-9)
            return result.value,times,preparation
        finally:self.lib.exact_close(handle)

def dense_reference(factors,shape):
    assert int(np.prod(shape))<=1000000
    joint=np.ones(shape,dtype=np.longdouble)
    for axes,a in factors:
        target=[1]*len(shape)
        for v in axes:target[v]=shape[v]
        joint*=np.asarray(a,dtype=np.longdouble).reshape(target)
    return float(joint.sum())

def signature(atom,domains):
    table,columns,axes,predicates=atom
    bindings=sorted(zip(axes,columns));assert len(set(axes))==len(axes)
    columns=[c for _,c in bindings];names=[domains[v] for v,_ in bindings]
    predicates=sorted([(c,op.__name__,float(v)) for c,op,v in predicates])
    return dict(table=table,columns=columns,domains=names,predicates=predicates)

def key_factor(db,tables,sig,directory):
    """SQL full-source grouping; independently check every key count with NumPy."""
    identity=hashlib.sha256(json.dumps(sig,sort_keys=True).encode()).hexdigest()
    path=directory/(identity+'.npz');meta_path=directory/(identity+'.json')
    if path.exists():return identity
    table=sig['table'];cols=sig['columns'];preds=sig['predicates'];conditions=[]
    op_by_name={op.__name__:op for op in OPS}
    conditions += [quote(c)+' IS NOT NULL' for c in cols]
    conditions += [quote(c)+' '+OPS[op_by_name[op]]+' '+repr(v) for c,op,v in preds]
    selected=[quote(c)+f' AS k{i}' for i,c in enumerate(cols)]+['COUNT(*) AS n']
    query='SELECT '+','.join(selected)+' FROM '+quote(table)+' WHERE '+(' AND '.join(conditions) or 'TRUE')
    if cols:query+=' GROUP BY ALL ORDER BY '+','.join(str(i+1) for i in range(len(cols)))
    start=time.perf_counter();result=db.execute(query).fetchnumpy();sql_seconds=time.perf_counter()-start
    count=np.asarray(result['n'],dtype=np.uint64)
    keys=np.column_stack([result['k'+str(i)] for i in range(len(cols))]).astype(np.int64) if cols else np.empty((1,0),np.int64)
    start=time.perf_counter();frame=tables[table];keep=np.ones(len(frame),bool)
    for c in cols:keep &= np.isfinite(frame[c].to_numpy())
    for c,op,v in preds:
        a=frame[c].to_numpy();keep &= np.isfinite(a)&op_by_name[op](a,v)
    if cols:
        raw=np.column_stack([frame[c].to_numpy()[keep] for c in cols]).astype(np.int64)
        if len(cols)==1:
            expected,n=np.unique(raw[:,0],return_counts=True);expected=expected.reshape(-1,1)
        else:expected,n=np.unique(raw,axis=0,return_counts=True)
        np.testing.assert_array_equal(keys,expected);np.testing.assert_array_equal(count,n)
    else:assert count.tolist()==[int(keep.sum())]
    validation_seconds=time.perf_counter()-start
    np.savez_compressed(path,keys=keys,counts=count)
    save(meta_path,dict(signature=sig,sql=query,sql_seconds=sql_seconds,
        independent_numpy_validation_seconds=validation_seconds,numpy_counts_verified=True,
        filtered_rows=int(count.sum()),groups=len(count),factor_sha256=sha(path)))
    return identity

def block_factor(db,keys,counts,sig,maps):
    dims=[];codes=np.zeros(len(counts),np.int64);data={}
    for j,d in enumerate(sig['domains']):
        domain_keys,labels,sizes=maps[d];positions=np.searchsorted(domain_keys,keys[:,j])
        np.testing.assert_array_equal(domain_keys[positions],keys[:,j])
        b=labels[positions].astype(np.int64);dims.append(len(sizes));codes=codes*len(sizes)+b;data['b'+str(j)]=b
    start=time.perf_counter_ns()
    a=np.bincount(codes,weights=counts,minlength=int(np.prod(dims))).reshape(dims)
    aggregation=(time.perf_counter_ns()-start)*1e-9
    # Independent block grouping of the SQL-verified original-key counts.
    if dims:
        data['n']=counts;db.register('verify_key_factor',pd.DataFrame(data))
        names=[quote('b'+str(j)) for j in range(len(dims))]
        answer=db.execute('SELECT '+','.join(names)+',SUM(n)::UBIGINT AS n FROM verify_key_factor GROUP BY ALL').fetchnumpy()
        expected=np.zeros(dims,dtype=np.uint64)
        expected[tuple(answer['b'+str(j)] for j in range(len(dims)))]=answer['n']
        np.testing.assert_array_equal(a,expected);db.unregister('verify_key_factor')
    else:assert float(a)==int(counts.sum())
    return a,aggregation

def worker(args):
    ds=args.dataset;directory=Path(args.output).resolve()/ds;directory.mkdir(parents=True,exist_ok=True)
    tables,domains,queries,compiled,*_=full.bench.study.load(ds)
    assert len(compiled)==QUERY_COUNTS[ds]
    source=directory/'source.bin'
    if not source.exists():full.write_source(source,tables,domains,{})
    source_hash=sha(source)
    workload_hash=hashlib.sha256(json.dumps([(sql(q),queries[i]['truth']) for i,q in enumerate(compiled)],sort_keys=True).encode()).hexdigest()
    db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='4GB'")
    db.execute("SET temp_directory='"+str(directory/'spill').replace("'","''")+"'")
    for t,frame in tables.items():db.register(t,frame)
    groups=directory/'key_factors';groups.mkdir(exist_ok=True)
    all_sigs={};identities=[]
    for q in compiled:
        identities.append([])
        for atom in q[0]:
            sig=signature(atom,q[1]);identity=key_factor(db,tables,sig,groups)
            all_sigs[identity]=sig;identities[-1].append(identity)
    save(directory/'query_factors.json',dict(identities=identities,signatures=all_sigs))
    print('KEY FACTORS',ds,len(all_sigs),'SQL and NumPy verified',flush=True)
    native=NativeFactors()
    source_files=[Path(__file__),ROOT/'cpp/tools/exact_factor_bridge.cpp',ROOT/'cpp/src/inference/factor_evaluator.cpp',
        ROOT/'full_scale_benchmark/EXACT_BLOCK_PARTITION_COMPARISON.md']
    hashes={str(p.relative_to(ROOT)):sha(p) for p in source_files}
    for strategy in STRATEGIES:
        output=directory/strategy;output.mkdir(exist_ok=True);path=output/'result.json'
        if path.exists():
            prior=json.loads(path.read_text());assert prior['status']=='complete' and prior['source_hashes']==hashes
            print('PRESERVED',ds,strategy,flush=True);continue
        old_path=PRIOR/ds/strategy/'result.json';old=json.loads(old_path.read_text())
        assert old['status']=='complete' and old['source_sha256']==source_hash and old['workload_sha256']==workload_hash
        map_path=MAPS/ds/strategy/'synopsis.bin';maps,_=full.read_synopsis(map_path)
        old_maps,_=read_packed(old_path.parent/'synopsis.bin')
        for d,(keys,labels,sizes) in maps.items():
            assert np.all(keys[1:]>keys[:-1]);np.testing.assert_array_equal(np.bincount(labels,minlength=len(sizes)),sizes)
            retained,retained_labels,retained_sizes=old_maps[d];positions=np.searchsorted(keys,retained)
            np.testing.assert_array_equal(keys[positions],retained);np.testing.assert_array_equal(labels[positions],retained_labels)
            np.testing.assert_array_equal(sizes,retained_sizes)
        record=dict(dataset=ds,strategy=strategy,name=old['name'],status='estimating',rows=[],
            source_sha256=source_hash,workload_sha256=workload_hash,source_hashes=hashes,
            environment=dict(platform=platform.platform(),python=sys.version,numpy=np.__version__,duckdb=duckdb.__version__,
                bridge_sha256=sha(LIB),base_static_library_sha256=sha(ROOT/'cpp/build-historical/libcardest.a')),
            fixed_partition=dict(path=str(map_path),sha256=sha(map_path),matches_prior_retained_maps=True,
                domains={d:dict(keys=len(k),blocks=len(s),sizes=s.tolist()) for d,(k,l,s) in maps.items()}),
            prior_result=dict(path=str(old_path),sha256=sha(old_path)),
            previous_partition_build_seconds=old['partition_build_seconds'],previous_synopsis_bytes=old['synopsis_bytes'],
            configuration=dict(exact_all_query_filters=True,exact_joint_block_scopes=True,sampling=False,
                frozen_partitions=True,warmups=2,repeats=args.repeats,native_evaluator='FactorEvaluator'))
        factor_cache={}
        for i,q in enumerate(compiled):
            shape=tuple(len(maps[d][2]) for d in q[1]);factors=[];atom_payload=[];aggregate_times=[]
            for atom,identity in zip(q[0],identities[i]):
                axes=tuple(sorted(atom[2]))
                if identity not in factor_cache:
                    with np.load(groups/(identity+'.npz')) as data:
                        a,aggregation=block_factor(db,data['keys'],data['counts'],all_sigs[identity],maps)
                    factor_cache[identity]=(a,aggregation)
                a,aggregation=factor_cache[identity];factors.append((axes,a));atom_payload.append(a);aggregate_times.append(aggregation)
            for v,(d,degree) in enumerate(zip(q[1],q[2])):
                assert degree==sum(v in atom[2] for atom in q[0])
                factors.append(((v,),maps[d][2].astype(float)**(1-degree)))
            reference=dense_reference(factors,shape)
            estimate,times,prepare=native.estimate(factors,args.repeats)
            assert math.isclose(estimate,reference,rel_tol=1e-9,abs_tol=1e-6),(ds,strategy,i,estimate,reference)
            previous=old['rows'][i];assert previous['sql']==sql(q) and previous['truth']==queries[i]['truth']
            row=dict(index=i,sql=sql(q),truth=queries[i]['truth'],estimate=estimate,qerror=qerror(estimate,queries[i]['truth']),
                reference_estimate=reference,native_reference_verified=True,prior_estimate=previous['estimate'],prior_qerror=previous['qerror'],
                local_count_distortion_q=qerror(previous['estimate'],estimate),
                signed_partition_error=estimate-queries[i]['truth'],signed_local_count_change=previous['estimate']-estimate,
                factor_identities=identities[i],exact_atoms=len(q[0]),prior_coverage=previous['conditional_coverage'],
                factor_contraction_seconds=times,contraction_median_seconds=float(np.median(times)),
                native_factor_preparation_seconds=prepare,factor_aggregation_seconds=sum(aggregate_times),
                exact_factor_dense_payload_bytes=sum(a.nbytes for a in atom_payload))
            assert math.isclose(row['signed_partition_error']+row['signed_local_count_change'],previous['estimate']-row['truth'],rel_tol=1e-10,abs_tol=1e-5)
            record['rows'].append(row)
        rows=record['rows'];record['summary']=dict(total=len(rows),qerror=metrics([r['qerror'] for r in rows]),
            prior_qerror=metrics([r['prior_qerror'] for r in rows]),local_count_distortion_q=metrics([r['local_count_distortion_q'] for r in rows]),
            contraction_ms=metrics([r['contraction_median_seconds']*1000 for r in rows]),
            false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in rows),
            prior_false_zeros=sum(r['truth']>0 and r['prior_estimate']==0 for r in rows),
            exact_atoms=sum(r['exact_atoms'] for r in rows),prior_exact_atoms=sum(r['prior_coverage']['summary_atoms'] for r in rows))
        record['status']='complete';save(path,record)
        print('COMPLETE',ds,strategy,record['summary'],flush=True)
    db.close()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    p.add_argument('--worker',action='store_true');p.add_argument('--dataset',choices=DATASETS)
    p.add_argument('--datasets',nargs='+',choices=DATASETS,default=list(DATASETS));p.add_argument('--repeats',type=int,default=7)
    args=p.parse_args();root=Path(args.output).resolve();root.mkdir(parents=True,exist_ok=True)
    if args.worker:return worker(args)
    for ds in args.datasets:
        with (root/(ds+'.log')).open('a') as log:
            child=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--worker','--dataset',ds,'--output',str(root),'--repeats',str(args.repeats)],stdout=log,stderr=subprocess.STDOUT)
        print(ds,'exit',child.returncode,flush=True)
        if child.returncode:raise RuntimeError('Dataset failed: '+ds+'; see its log')

if __name__=='__main__':main()
