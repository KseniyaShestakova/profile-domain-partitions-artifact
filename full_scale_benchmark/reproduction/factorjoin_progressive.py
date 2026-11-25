"""Query-local progressive reuse for the pinned FactorJoin 2D estimator.

The artifact's old get_cardinality_bound_all consumes 1D dictionary factors,
whereas its current BN producer emits 2D array factors. This adapter retains the
working 2D bound algorithm and memoizes its conditional distributions and
intermediate elimination factors across connected subplans. No upstream source,
binning, independence assumption, elimination order or rejection rule is changed.
Caches exist for one planning invocation only, including warmups/repetitions.
"""
import copy
from contextlib import ExitStack, contextmanager
import pickle
import time

import numpy as np
from common import subset


def clone(value):
    """Copy mutable metadata, sharing numerical arrays read-only downstream."""
    if isinstance(value,np.ndarray): return value
    if isinstance(value,list): return [clone(v) for v in value]
    if isinstance(value,tuple): return tuple(clone(v) for v in value)
    if isinstance(value,dict): return {k:clone(v) for k,v in value.items()}
    return copy.copy(value)


@contextmanager
def replace(instance,name,value):
    existed=name in instance.__dict__
    previous=instance.__dict__.get(name)
    setattr(instance,name,value)
    try: yield
    finally:
        if existed: setattr(instance,name,previous)
        else: delattr(instance,name)


class Reuse:
    def __init__(self,model):
        self.model=model
        self.stats=dict(bn_computations=0,bn_reuses=0,elimination_computations=0,elimination_reuses=0)
        # Holding arrays prevents Python id recycling during a session.
        self.arrays={}

    def memo(self,method):
        cache={}
        def call(*args,**kwargs):
            key=pickle.dumps((args,kwargs),protocol=4)
            if key in cache:
                self.stats['bn_reuses']+=1
                return clone(cache[key])
            self.stats['bn_computations']+=1
            value=method(*args,**kwargs)
            cache[key]=clone(value)
            return clone(value)
        return call

    @contextmanager
    def active(self):
        cache={}
        original=self.model.eliminate_one_key_group
        def eliminate(tables,group,factors,keys):
            ordered=tuple(tables)
            def signature(table):
                factor=factors[table]
                self.arrays[id(factor.pdfs)]=factor.pdfs
                return (table,id(factor.pdfs),tuple(factor.variables),tuple(factor.equivalent_variables),
                        id(self.model.table_buckets[table]),keys[group][table])
            key=(group,tuple(signature(t) for t in ordered))
            if key in cache:
                self.stats['elimination_reuses']+=1
                result,changed=cache[key]
                for table,factor in changed.items():
                    factors[table]=copy.copy(factor)
                    factors[table].variables=list(factor.variables)
                    factors[table].equivalent_variables=list(factor.equivalent_variables)
                return result
            self.stats['elimination_computations']+=1
            before={t:factors[t] for t in ordered}
            result=original(tables,group,factors,keys)
            changed={t:factors[t] for t in ordered if factors[t] is not before[t]}
            for factor in changed.values(): self.arrays[id(factor.pdfs)]=factor.pdfs
            cache[key]=(result,changed)
            return result
        with ExitStack() as stack:
            for bn in self.model.bns.values():
                # Install both wrappers before work starts. Nested scalar BN
                # inference is keyed separately by its complete arguments.
                for name in ('query','query_id_prob'):
                    stack.enter_context(replace(bn,name,self.memo(getattr(bn,name))))
            stack.enter_context(replace(self.model,'eliminate_one_key_group',eliminate))
            yield self


class Progressive:
    def __init__(self,base):
        self.base=base
        self.metrics=dict(base.metrics,inference_policy='query-local progressive 2D conditional/intermediate-factor reuse; no cross-query answers')

    def __getattr__(self,name): return getattr(self.base,name)

    def estimate(self,query):
        # Full-query standalone latency keeps its historical scope. Progressive
        # planning latency is measured separately, including creation of caches.
        return self.base.estimate(query)

    def estimate_subplans(self,query,masks):
        start=time.perf_counter()
        session=Reuse(self.base.model)
        values={}
        try:
            with session.active():
                for mask in masks:
                    values[mask]=float(self.base.estimate(subset(query,mask)))
        finally:
            self.last_subplan_trace=dict(session.stats,seconds=time.perf_counter()-start,
                estimates={str(m):v for m,v in values.items()},
                cache_scope='one query and repetition; cleared on success and failure')
        return values
