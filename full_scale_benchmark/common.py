"""Shared query contract, with SQL bag semantics and numeric encoded predicates."""
import os
for k in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS'):
    os.environ[k] = '1'
import json
import sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'cpp/tools'))
import benchmark_full_preprocessing as full
DATASETS = ('stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds')
QUERY_COUNTS = dict(zip(DATASETS,(146,70,70,106,53,53,120)))
METHODS = ('ours','factorjoin','bayescard','duckdb','deepdb','flat','sumrdf','price','wanderjoin','lpbound','postgres')
OPS = {np.equal:'=', np.not_equal:'!=', np.less:'<', np.less_equal:'<=', np.greater:'>', np.greater_equal:'>='}


def quote(s):
    return '"'+s.replace('"','""')+'"'


def subset(query, mask):
    atoms, domains, _ = query
    selected = [a for i,a in enumerate(atoms) if mask & (1 << i)]
    # A column that has no equality partner in this subquery is not a join
    # binding. Keeping it would incorrectly discard NULL rows in block/RDF
    # factors even though the corresponding SQL COUNT includes those rows.
    counts={v:sum(axes.count(v) for _,_,axes,_ in selected) for _,_,axes,_ in selected for v in axes}
    used=sorted(v for v,count in counts.items() if count>1)
    trimmed=[]
    for table,columns,axes,predicates in selected:
        bindings=[(column,used.index(axis)) for column,axis in zip(columns,axes) if axis in used]
        trimmed.append((table,[c for c,_ in bindings],[v for _,v in bindings],predicates))
    return trimmed,[domains[v] for v in used],[counts[v] for v in used]


def sql(query, order=None):
    atoms, _, _ = query
    order = list(range(len(atoms))) if order is None else order
    seen, sources, conditions = {}, [], []
    for i in order:
        t, cols, axes, preds = atoms[i]
        alias = 'a'+str(i)
        sources.append(quote(t)+' AS '+alias)
        for col,v in zip(cols,axes):
            ref=alias+'.'+quote(col)
            if v in seen: conditions.append(ref+'='+seen[v])
            else: seen[v]=ref
        for col,op,value in preds:
            if not np.isfinite(float(value)): raise ValueError('Nonfinite predicate literal')
            conditions.append(alias+'.'+quote(col)+' '+OPS[op]+' '+repr(float(value)))
    return 'SELECT COUNT(*) FROM '+', '.join(sources)+' WHERE '+(' AND '.join(conditions) or 'TRUE')


def query_text(query):
    atoms, domains, _ = query
    lines=[f'{len(domains)} {len(atoms)}', ' '.join(map(json.dumps,domains))]
    for t,cols,axes,preds in atoms:
        lines.append(f'{json.dumps(t)} {len(cols)} {len(preds)}')
        lines += [f'{json.dumps(c)} {v}' for c,v in zip(cols,axes)]
        lines += [f'{json.dumps(c)} {full.bench.OPS[op]} F {float(v)!r}' for c,op,v in preds]
    return '\n'.join(lines)+'\n'


def qerror(estimate, truth):
    a,b=max(float(estimate),1.),max(float(truth),1.)
    return max(a/b,b/a)


def summary(rows):
    good=[r for r in rows if r.get('estimate') is not None]
    errors=[r['qerror'] for r in good]
    return dict(queries=len(rows), succeeded=len(good),
                median_qerror=float(np.median(errors)) if errors else None,
                p95_qerror=float(np.quantile(errors,.95)) if errors else None,
                median_estimation_ms=float(np.median([r['estimation_seconds'] for r in good]))*1000 if good else None,
                false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in good))
