"""Independent SQL verification of every stored conditional count on full IMDb."""
import argparse,ctypes as C,hashlib,json,struct,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common import full,query_text,subset
import native_api as native
import numpy as np
import pandas as pd
import duckdb
ROOT=Path(__file__).resolve().parents[2]
NULL=np.iinfo(np.int64).min


def read_counts(path):
    result={}
    with path.open('rb') as f:
        def u():return struct.unpack('<Q',f.read(8))[0]
        def arr(dtype):return np.fromfile(f,dtype,u())
        def name():return arr('u1').tobytes().decode()
        version=u();assert version in (0x4345434F554E5431,0x4345434F554E5432,0x4345434F554E5433)
        for _ in range(u()):
            t=name();key=name();domain=name();marginal_only=bool(f.read(1)[0]) if version==0x4345434F554E5433 else False;attrs=[name() for _ in range(u())]
            raw=arr('<i8');offsets=arr('<u4');tuples=raw.reshape(len(offsets)-1,len(attrs));blocks=arr('<u4');counts=arr('<u8');totals=arr('<u8')
            marginals={}
            if version>=0x4345434F554E5432:
                for _ in range(u()):
                    c=name();marginals[c]=(arr('<i8'),arr('<u8'))
            result[t]=dict(key=key,domain=domain,marginal_only=marginal_only,attrs=attrs,tuples=tuples,offsets=offsets,blocks=blocks,counts=counts,totals=totals,marginals=marginals)
        assert f.read()==b''
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--reference',type=Path,required=True);a=p.parse_args()
    synopsis=a.run/'synopsis.bin';summaries=read_counts(synopsis.with_suffix('.bin.counts'))
    maps,_=full.read_synopsis(a.reference/'synopsis.bin');keys,labels,sizes=maps['movie']
    connection=duckdb.connect(str(ROOT/'imdb_full_study/data/imdb_full.duckdb'),read_only=True)
    connection.execute('SET threads=1');connection.execute("SET memory_limit='4GB'")
    mapping=pd.DataFrame({'__key':keys,'__block':labels});connection.register('partition_map',mapping)
    evidence={};total_entries=0
    for t,s in summaries.items():
        attrs=s['attrs'];expressions=[f'COALESCE(CAST(t."{c}" AS BIGINT),{NULL}) AS "{c}"' for c in attrs]
        expressions += [f'COALESCE(m.__block,{len(sizes)}) AS block','COUNT(*) AS n']
        sql='SELECT '+', '.join(expressions)+f' FROM "{t}" t LEFT JOIN partition_map m ON t."{s["key"]}"=m.__key GROUP BY ALL ORDER BY '+','.join(str(i+1) for i in range(len(attrs)+1))
        expected=connection.execute(sql).fetchnumpy()
        repeated=np.repeat(s['tuples'],np.diff(s['offsets'].astype(np.int64)),axis=0)
        for i,c in enumerate(attrs):np.testing.assert_array_equal(expected[c],repeated[:,i])
        np.testing.assert_array_equal(expected['block'],s['blocks']);np.testing.assert_array_equal(expected['n'],s['counts'])
        assert int(s['counts'].sum())==connection.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
        for c,(values,counts) in s['marginals'].items():
            observed=pd.DataFrame({c:repeated[:,attrs.index(c)],'block':s['blocks'],'n':s['counts']}).groupby([c,'block'])['n'].sum().unstack(fill_value=0).reindex(columns=range(len(sizes)+1),fill_value=0)
            np.testing.assert_array_equal(observed.index.to_numpy(),values)
            np.testing.assert_array_equal(observed.to_numpy().reshape(-1),counts)
        evidence[t]=dict(marginal_attributes=list(s['marginals']),attributes=attrs,tuples=len(s['tuples']),nonzero_counts=len(s['counts']),population=int(s['counts'].sum()),all_sql_groups_equal=True)
        total_entries+=len(s['counts']);print(t,evidence[t],flush=True)
    connection.close()
    # An independent NumPy factor contraction, including every optimizer subset.
    domains={'movie':[(t,s['key']) for t,s in sorted(summaries.items())]}
    queries=json.loads((ROOT/'imdb_full_study/queries.json').read_text())
    compiled=full.bench.study.ref.base.compile_queries(queries,domains)
    native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
    native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_close.argtypes=[C.c_void_p]
    handle=C.c_void_p();native.call('ce_session_open',str(synopsis).encode(),C.byref(handle));checks=0;max_relative=0.
    factor_cache={}
    try:
        for qi,q in enumerate(compiled):
            for mask in range(1,1<<len(q[0])):
                sub=subset(q,mask);factors=[]
                for table,columns,axes,predicates in sub[0]:
                    cache_key=(table,tuple((c,op.__name__,v) for c,op,v in predicates))
                    if cache_key in factor_cache:
                        f=factor_cache[cache_key];factors.append(f[:-1] if axes else f.sum());continue
                    s=summaries[table];keep=np.ones(len(s['tuples']),bool)
                    for c,op,v in predicates:
                        values=s['tuples'][:,s['attrs'].index(c)];keep &= (values!=NULL)&op(values,v)
                    entries=np.repeat(keep,np.diff(s['offsets'].astype(np.int64)))
                    f=np.bincount(s['blocks'][entries],weights=s['counts'][entries],minlength=len(sizes)+1)
                    factor_cache[cache_key]=f
                    factors.append(f[:-1] if axes else f.sum())
                if sub[1]:
                    expected=float((np.prod(factors,axis=0)/np.power(sizes.astype(float),len(factors)-1)).sum())
                else:expected=float(np.prod(factors))
                actual=C.c_double();cache=C.c_size_t();native.call('ce_session_estimate',handle,query_text(sub).encode(),C.byref(actual),C.byref(cache))
                np.testing.assert_allclose(actual.value,expected,rtol=1e-12,atol=1e-7)
                max_relative=max(max_relative,abs(actual.value-expected)/max(1,abs(expected)));checks+=1
    finally:native.lib.ce_session_close(handle)
    report=dict(tables=evidence,nonzero_counts_verified=total_entries,query_and_subquery_checks=checks,max_relative_error=max_relative,uses_workload_filters=False,synopsis_sha256=hashlib.sha256(synopsis.read_bytes()).hexdigest(),counts_sha256=hashlib.sha256(synopsis.with_suffix('.bin.counts').read_bytes()).hexdigest())
    (a.run/'conditional_validation.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))

if __name__=='__main__':main()
