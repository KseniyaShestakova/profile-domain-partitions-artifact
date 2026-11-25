"""Lossless finite-domain order encoding for LpBound's integer frontend.

Distinct observed values become positive even integers. An unobserved literal
maps to the odd gap at its insertion point. All comparison operators retain
their meaning, including equality and strict bounds. Join-role components share
one dictionary; NULL remains NULL. No cardinality labels or query filters are
used to construct dictionaries.
"""
import pickle
import numpy as np
import pandas as pd


class RankEncoding:
    def __init__(self,tables,domains):
        roles=[(t,c) for t,df in tables.items() for c in df]
        parent={r:r for r in roles}
        def root(r):
            while parent[r]!=r:
                parent[r]=parent[parent[r]];r=parent[r]
            return r
        for members in domains.values():
            for role in members[1:]:parent[root(tuple(role))]=root(tuple(members[0]))
        groups={}
        for role in roles:groups.setdefault(root(role),[]).append(role)
        self.dictionaries=[];self.columns={}
        for members in groups.values():
            arrays=[]
            for t,c in members:
                data=tables[t][c].dropna()
                assert pd.api.types.is_numeric_dtype(data.dtype),(t,c,data.dtype)
                if pd.api.types.is_integer_dtype(data.dtype):
                    assert (data.abs()<=2**53).all(),'Integer outside exact float64 transport'
                values=data.to_numpy(dtype=np.float64)
                assert np.isfinite(values).all(),'Nonfinite numeric value'
                arrays.append(values)
            values=np.unique(np.concatenate(arrays))
            assert len(values)<2**52,'Encoded codes must remain exact'
            group=len(self.dictionaries);self.dictionaries.append(values)
            for role in members:self.columns[role]=group

    def values(self,table,column):return self.dictionaries[self.columns[table,column]]

    def literal(self,table,column,value):
        value=float(value)
        assert np.isfinite(value),'Nonfinite predicate literal'
        values=self.values(table,column);i=int(np.searchsorted(values,value))
        return 2*(i+1) if i<len(values) and values[i]==value else 2*i+1

    def encode_tables(self,tables):
        output={}
        for table,frame in tables.items():
            converted={}
            for column in frame:
                source=frame[column];mask=source.notna().to_numpy()
                codes=pd.array(np.zeros(len(source),dtype=np.int64),dtype='Int64')
                codes[mask]=2*(np.searchsorted(self.values(table,column),source[mask].to_numpy(dtype=np.float64))+1)
                codes[~mask]=pd.NA
                converted[column]=codes
            output[table]=pd.DataFrame(converted,index=frame.index)
        return output

    def statement(self,query,operators):
        sources=[];conditions=[];seen={}
        for i,(table,columns,axes,predicates) in enumerate(query[0]):
            alias='a'+str(i);sources.append(table+' AS '+alias)
            for column,axis in zip(columns,axes):
                ref=alias+'.'+column
                if axis in seen:conditions.append(ref+'='+seen[axis])
                else:seen[axis]=ref
            for column,op,value in predicates:
                conditions.append(alias+'.'+column+' '+operators[op]+' '+str(self.literal(table,column,value)))
        return 'SELECT COUNT(*) FROM '+', '.join(sources)+' WHERE '+(' AND '.join(conditions) or 'TRUE')

    def save(self,path):path.write_bytes(pickle.dumps(self,pickle.HIGHEST_PROTOCOL))
