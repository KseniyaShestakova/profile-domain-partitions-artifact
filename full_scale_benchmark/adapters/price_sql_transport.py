"""Exact predicate transport for declared integer columns; no estimated bounds."""
import numpy as np


def singleton_integer_ranges(predicates, integer_columns):
    """Translate x>=n AND x<n+1 into x=n on an integer column only.

    PRICE's discrete summary supports equality, whereas its continuous range
    feature can assign zero mass at the observed maximum. This changes neither
    the selected rows nor the query sent to the measured DuckDB executor.
    """
    predicates=list(predicates)
    rewritten={}
    for column in integer_columns:
        entries=[(i,op,value) for i,(c,op,value) in enumerate(predicates) if c==column]
        if len(entries)!=2:continue
        lower=[(i,v) for i,op,v in entries if op is np.greater_equal]
        upper=[(i,v) for i,op,v in entries if op is np.less]
        if len(lower)!=1 or len(upper)!=1:continue
        low=float(lower[0][1]);high=float(upper[0][1])
        if np.isfinite(low) and low.is_integer() and high==low+1:
            first=min(lower[0][0],upper[0][0]);last=max(lower[0][0],upper[0][0])
            rewritten[first]=(column,np.equal,low);rewritten[last]=None
    return [rewritten.get(i,p) for i,p in enumerate(predicates) if i not in rewritten or rewritten[i] is not None]
