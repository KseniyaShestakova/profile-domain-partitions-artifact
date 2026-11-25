"""Independent SQL/NumPy checks for packed conditional-count deployments."""
import json,struct
from pathlib import Path
import numpy as np
import pandas as pd
from validate_conditional_counts import read_counts
NULL=np.iinfo(np.int64).min


def read_packed(path):
    with path.open('rb') as f:
        assert f.readline()==b'CARDEST_PACKED_V1\n'
        def u():return struct.unpack('<Q',f.read(8))[0]
        def arr(dtype):return np.fromfile(f,dtype,u())
        def name():return arr('u1').tobytes().decode()
        maps={}
        for _ in range(u()):
            d=name();complete=bool(f.read(1)[0]);keys=arr('<i8');labels=arr('<u4');sizes=arr('<u8');maps[d]=(keys,labels,sizes)
            assert not complete
        tables={}
        for _ in range(u()):
            table=name();population=u();a={'__w':arr('<f8')}
            for _ in range(u()):
                c=name();kind=f.read(1)[0];v=arr('<i8' if kind==0 else '<f8');bits=arr('u1')
                valid=np.unpackbits(bits,bitorder='little')[:len(v)].astype(bool)
                v=v.astype(float);v[~valid]=np.nan;a[c]=v
            tables[table]=a
        assert not f.read()
    return maps,tables


def verify_summaries(db,summary_path,full_maps):
    summaries=read_counts(summary_path);evidence={}
    for t,s in summaries.items():
        keys,labels,sizes=full_maps[s['domain']];width=len(sizes)+1
        db.register('validation_map',pd.DataFrame({'__key':keys,'__block':labels}))
        join=f' FROM "{t}" t LEFT JOIN validation_map m ON t."{s["key"]}"=m.__key '
        block=f'COALESCE(m.__block,{len(sizes)})'
        totals=db.execute(f'SELECT {block} AS b,COUNT(*) AS n'+join+' GROUP BY ALL').fetchall()
        actual=np.zeros(width,dtype=np.uint64)
        for b,n in totals:actual[b]=n
        np.testing.assert_array_equal(actual,s['totals'])
        joint_entries=0
        if not s['marginal_only']:
            attrs=s['attrs'];expressions=[f'COALESCE(CAST(t."{c}" AS BIGINT),{NULL}) AS "{c}"' for c in attrs]
            expressions += [block+' AS block','COUNT(*) AS n']
            expected=db.execute('SELECT '+','.join(expressions)+join+' GROUP BY ALL ORDER BY '+','.join(str(i+1) for i in range(len(attrs)+1))).fetchnumpy()
            repeated=np.repeat(s['tuples'],np.diff(s['offsets'].astype(np.int64)),axis=0)
            for i,c in enumerate(attrs):np.testing.assert_array_equal(expected[c],repeated[:,i])
            np.testing.assert_array_equal(expected['block'],s['blocks']);np.testing.assert_array_equal(expected['n'],s['counts']);joint_entries=len(s['counts'])
        marginal_entries=0
        for c,(values,counts) in s['marginals'].items():
            expected=db.execute(f'SELECT COALESCE(CAST(t."{c}" AS BIGINT),{NULL}) AS value,{block} AS block,COUNT(*) AS n'+join+' GROUP BY ALL ORDER BY 1,2').fetchnumpy()
            actual=np.zeros((len(values),width),dtype=np.uint64)
            indices=np.searchsorted(values,expected['value']);np.testing.assert_array_equal(values[indices],expected['value'])
            actual[indices,expected['block']]=expected['n'];np.testing.assert_array_equal(actual.reshape(-1),counts)
            marginal_entries+=len(expected['n'])
        evidence[t]=dict(marginal_only=s['marginal_only'],joint_entries=joint_entries,marginal_entries=marginal_entries,population=int(s['totals'].sum()),sql_parity=True,attributes=s['attrs'],marginal_attributes=list(s['marginals']))
        db.unregister('validation_map')
    return summaries,evidence


class HybridReference:
    def __init__(self,maps,samples,summaries,domains):
        self.maps=maps;self.samples=samples;self.summaries=summaries;self.cache={}
        for domain,roles in domains.items():
            keys,labels,_=maps[domain]
            for table,column in roles:
                a=samples[table];v=a[column];valid=np.isfinite(v);b=np.full(len(v),-1,dtype=np.int64)
                positions=np.searchsorted(keys,v[valid]);np.testing.assert_array_equal(keys[positions],v[valid]);b[valid]=labels[positions]
                a['__b_'+column]=b
    def estimate(self,q):
        atoms,domains,degrees=q;shape=tuple(len(self.maps[d][2]) for d in domains)
        if np.prod(shape,dtype=np.int64)>1000000:return None
        joint=np.ones(shape);covered=0
        for table,columns,axes,predicates in atoms:
            s=self.summaries.get(table);use=len(domains)<=2 and s is not None and len(columns)<=1
            use=use and (not columns or (columns[0]==s['key'] and domains[axes[0]]==s['domain']))
            use=use and all(c in s['attrs'] for c,_,_ in predicates)
            if use and s['marginal_only'] and predicates:use=len({c for c,_,_ in predicates})==1 and predicates[0][0] in s['marginals']
            dims=tuple(shape[v] for v in axes)
            if use:
                covered+=1;identity=(table,tuple((c,op.__name__,float(v)) for c,op,v in predicates))
                if identity not in self.cache:
                    width=len(s['totals'])
                    if not predicates:counts=s['totals'].astype(float)
                    elif s['marginal_only']:
                        vals,raw=s['marginals'][predicates[0][0]];keep=vals!=NULL
                        for _,op,v in predicates:keep &= op(vals,v)
                        counts=raw.reshape(len(vals),width)[keep].sum(axis=0,dtype=float)
                    else:
                        keep=np.ones(len(s['tuples']),bool)
                        for c,op,v in predicates:
                            vals=s['tuples'][:,s['attrs'].index(c)];keep &= (vals!=NULL)&op(vals,v)
                        entries=np.repeat(keep,np.diff(s['offsets'].astype(np.int64)))
                        counts=np.bincount(s['blocks'][entries],weights=s['counts'][entries],minlength=width)
                    self.cache[identity]=counts
                counts=self.cache[identity];factor=counts[:-1] if axes else np.asarray(counts.sum())
            else:
                a=self.samples[table];keep=np.ones(len(a['__w']),bool)
                for c,op,v in predicates:keep &= np.isfinite(a[c])&op(a[c],v)
                for c in columns:keep &= a['__b_'+c]>=0
                codes=np.zeros(keep.sum(),np.int64)
                for c,n in zip(columns,dims):codes=codes*n+a['__b_'+c][keep]
                factor=np.bincount(codes,weights=a['__w'][keep],minlength=int(np.prod(dims))).reshape(dims)
            if axes:factor=factor.transpose(np.argsort(axes))
            target=[1]*len(shape)
            for axis in axes:target[axis]=shape[axis]
            joint*=factor.reshape(target)
        for axis,(domain,degree) in enumerate(zip(domains,degrees)):
            size=self.maps[domain][2].astype(float);norm=np.zeros_like(size);np.power(size,1-degree,out=norm,where=size>0)
            target=[1]*len(shape);target[axis]=len(size);joint*=norm.reshape(target)
        return float(joint.sum()),covered
