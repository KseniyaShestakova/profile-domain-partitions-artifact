"""Adapter-only schema views and return-1 guards for unchanged FactorJoin APIs."""
import copy
from itertools import combinations
import pickle
import numpy as np


def pair_bucket_views(model, frames, prepared, key_attrs, bin_sizes, buckets, original_generate):
    """Generate all schema key-pair views using the original statistics routine.

    Reuse the original prepared bin IDs, including the upstream naive-binning
    assignments. Do not re-bin with a replacement formula or use query labels.
    """
    views={}
    for table,keys in key_attrs.items():
        if len(keys)<=2: continue
        raw=frames[table].copy(deep=True)
        for key in keys:
            values=raw[key].to_numpy(copy=True)
            values[np.isnan(values)]=-1
            values[values<0]=-1
            raw[key]=values+1  # Exact original process_stats_data key transport.
        ids={key:prepared[table][key].to_numpy(copy=True) for key in keys}
        modes=model.table_buckets[table].oned_bin_modes
        for pair in combinations(keys,2):
            generated=original_generate({table:raw},ids,{table:list(pair)},
                {table:bin_sizes[table]},modes,buckets)[table]
            views[table,tuple(sorted(pair))]=generated
    return views


def estimate(model, statement, singleton_table=None, pair_views=None):
    """Honor original return-1 rejection before entering unguarded inference.

    Full-query inference and BN inference are unchanged. Selecting a projected
    bucket object changes model metadata only; original functions are not patched.
    """
    tables,conditions,_,join_keys=model.parse_query_simple(statement)
    if tables is None or conditions is None:
        return 1.
    for table,predicates in conditions.items():
        if predicates:
            decoded,_=model.bns[table].query_decoding(copy.deepcopy(predicates))
            if decoded is None:
                return 1.
    if singleton_table is not None:
        return float(model.bns[singleton_table].query(copy.deepcopy(conditions.get(singleton_table,{}))))
    previous={}
    try:
        for table,keys in join_keys.items():
            if len(keys)>2:
                raise NotImplementedError('Original FactorJoin inference supports at most two active join keys per table')
            key=table,tuple(sorted(keys))
            if pair_views and key in pair_views:
                previous[table]=model.table_buckets[table]
                model.table_buckets[table]=pair_views[key]
        return float(model.get_cardinality_bound_one(statement))
    finally:
        model.table_buckets.update(previous)


def dump_views(path,views):
    path.write_bytes(pickle.dumps(views,pickle.HIGHEST_PROTOCOL))
