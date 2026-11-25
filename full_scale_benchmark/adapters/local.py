"""Native C++ synopsis, DuckDB statistics, and an explicit Wander Join implementation."""
import ctypes as C
import hashlib
import json
import pickle
import subprocess
import time
import numpy as np
from common import full, query_text, sql
from build_paths import executable, native_library
import native_api as native


class Ours:
    def __init__(self,tables,domains,training,directory,config):
        source=directory/'source.bin';output=directory/'synopsis.bin'
        sampling=config.get('sampling_strategy','workload_block')
        full.write_source(source,tables,domains,training if sampling=='workload_block' else {})
        strategy=config.get('partition_strategy','degree_preserved')
        repetitions=config.get('preprocess_repeats',1)
        rows_per_table=config.get('rows_per_table',8192)
        table_rows={t:int(n) for t,n in config.get('table_rows',{}).items()}
        overrides=[f'{table}={rows}' for table,rows in sorted(table_rows.items())]
        if sampling=='conditional_budget': overrides.append('--byte-budget='+str(config['synopsis_budget_bytes']))
        binary=executable('cardest_preprocess_benchmark')
        child=subprocess.run([str(binary),str(source),str(output),str(repetitions),str(config['seed']),strategy,sampling,str(rows_per_table),*overrides],text=True,capture_output=True,check=True)
        timings=[json.loads(line) for line in child.stdout.splitlines()]
        if sampling.startswith('conditional'):
            synopsis=output
            state_bytes=output.stat().st_size+output.with_suffix('.bin.counts').stat().st_size
            budget=None if sampling=='conditional_unlimited' else config.get('synopsis_budget_bytes',31766321)
            if budget is not None and state_bytes>budget: raise ValueError(f'Conditional synopsis {state_bytes} exceeds {budget}-byte budget')
            sample_rows={t:min(table_rows.get(t,rows_per_table),len(df)) for t,df in tables.items()}
        else:
            maps,sample=full.read_synopsis(output)
            full.bench.FIX=directory
            synopsis,_=full.bench.write_fixture(sample,tables,{d:x[0] for d,x in maps.items()},{d:x[1] for d,x in maps.items()},[],[])
            state_bytes=output.stat().st_size
            sample_rows={t:len(a['__w']) for t,a in sample.items()}
        self.summary_metadata=json.loads(output.with_suffix('.bin.summary.json').read_text()) if sampling.startswith('conditional') else None
        self.lib=native.lib;self.handle=C.c_void_p();self.cache=C.c_size_t()
        self.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
        self.lib.ce_session_open.restype=C.c_int
        self.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
        self.lib.ce_session_estimate.restype=C.c_int
        self.lib.ce_session_close.argtypes=[C.c_void_p]
        native.call('ce_session_open',str(synopsis).encode(),C.byref(self.handle))
        self.metrics=dict(preprocessing_seconds=timings[0]['total'],
                          warm_preprocessing_seconds=next((r['total'] for r in timings if r['repeat']>=0),None),
                          preprocessing_note='First native construction; optional extra warmed builds are separately recorded',
                          preprocessing_stages=timings, serialized_state_bytes=state_bytes,
                          state_size_kind=('packed partial maps and bit-validity samples plus exact-count sidecar' if sampling in ('conditional_budget','conditional_unlimited') else ('V2 text samples/maps plus count sidecar' if sampling=='conditional' else 'packed binary synopsis; runtime encoded-column cache reported separately')),
                          backend=native.backend_name(), partition_strategy=strategy, sampling_strategy=sampling,
                          rows_per_table=rows_per_table, table_rows=table_rows,
                          actual_sample_rows=sample_rows,
                          conditional_summary_metadata=self.summary_metadata,
                          synopsis_budget_bytes=config.get('synopsis_budget_bytes',31766321) if sampling in ('conditional','conditional_budget') else None,
                          native_library_sha256=hashlib.sha256(native_library().read_bytes()).hexdigest(),
                          partition_rank=(32 if strategy=='rank32' else (16 if strategy in ('spectral','degree_preserved','heavy') else None)),
                          preserve_degrees=strategy=='degree_preserved',
                          protect_heavy=strategy in ('heavy','frequency'),
                          preprocess_binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                          config=f"{strategy}/K64/{rows_per_table} rows/table/overrides={table_rows}/{sampling}/seed{config['seed']}")
    def estimate(self,query):
        result=C.c_double()
        native.call('ce_session_estimate',self.handle,query_text(query).encode(),C.byref(result),C.byref(self.cache))
        self.metrics['runtime_encoded_cache_bytes']=self.cache.value
        return result.value
    def summary_coverage(self,query):
        self.lib.ce_session_summary_coverage.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_size_t),C.POINTER(C.c_size_t)]
        covered=C.c_size_t();atoms=C.c_size_t()
        native.call('ce_session_summary_coverage',self.handle,query_text(query).encode(),C.byref(covered),C.byref(atoms))
        return dict(summary_atoms=covered.value,total_atoms=atoms.value)
    def close(self):
        if self.handle:
            self.lib.ce_session_close(self.handle);self.handle=None


class DuckDB:
    def __init__(self,tables,domains,training,directory,config):
        self.db=config['db']
        tick=time.perf_counter();self.db.execute('ANALYZE')
        self.metrics=dict(preprocessing_seconds=None,analyze_seconds=time.perf_counter()-tick,
                          serialized_state_bytes=None,state_size_kind='DuckDB does not expose isolated persistent optimizer-statistics bytes through this API',
                          preprocessing_note='ANALYZE only; automatic column statistics built during shared ingestion are not isolated',
                          estimation_scope='EXPLAIN planning including cardinality estimation')
    def estimate(self,query):
        plan=json.loads(self.db.execute('EXPLAIN (FORMAT JSON) '+sql(query)).fetchone()[1])
        def visit(node):
            if node['name'].strip() in ('UNGROUPED_AGGREGATE','AGGREGATE'):
                child=node['children'][0]
                if child['name'].strip()=='EMPTY_RESULT':return 0.
                while 'Estimated Cardinality' not in child.get('extra_info',{}):
                    if len(child.get('children',[]))!=1: raise ValueError('Missing estimated cardinality')
                    child=child['children'][0]
                return float(child['extra_info']['Estimated Cardinality'])
            for c in node.get('children',[]):
                result=visit(c)
                if result is not None:return result
        value=visit(plan[0])
        if value is None: raise ValueError('Missing pre-aggregate estimate')
        return value


class WanderJoin:
    """Uniform indexed random walks, zero on failed walks, inverse-probability weight.

    This is a reference reimplementation, not the upstream XDB executable.
    Indexes and full source columns are retained and charged to this method.
    """
    def __init__(self,tables,domains,training,directory,config):
        tick=time.perf_counter()
        self.tables={t:{c:np.ascontiguousarray(df[c].to_numpy()) for c in df} for t,df in tables.items()}
        self.indices={}
        for roles in domains.values():
            for t,c in roles:
                values=self.tables[t][c];valid=np.flatnonzero(np.isfinite(values));order=valid[np.argsort(values[valid],kind='stable')]
                keys,starts,counts=np.unique(values[order],return_index=True,return_counts=True)
                self.indices[t,c]=(keys,starts,counts,order)
        self.walks=config['walks'];self.seed=config['seed']
        self.metrics=dict(preprocessing_seconds=time.perf_counter()-tick,
                          serialized_state_bytes=None,state_size_kind='full encoded source columns plus sorted join indexes',
                          retained_array_bytes=sum(a.nbytes for t in self.tables.values() for a in t.values())+sum(a.nbytes for arrays in self.indices.values() for a in arrays),
                          implementation='reference Wander Join, fixed atom order, no adaptive walk-order optimization',walks=self.walks)
        path=directory/'wanderjoin.pkl'
        with path.open('wb') as f:pickle.dump((self.tables,self.indices),f,pickle.HIGHEST_PROTOCOL)
        self.metrics['serialized_state_bytes']=path.stat().st_size
    def estimate(self,query):
        rng=np.random.default_rng(self.seed);atoms=query[0];total=0.
        for _ in range(self.walks):
            bound={};weight=1.
            for t,cols,axes,preds in atoms:
                candidates=None
                for c,axis in zip(cols,axes):
                    if axis in bound:
                        keys,starts,counts,order=self.indices[t,c];pos=np.searchsorted(keys,bound[axis])
                        if pos==len(keys) or keys[pos]!=bound[axis]: candidates=np.empty(0,np.int64)
                        else: candidates=order[starts[pos]:starts[pos]+counts[pos]]
                        break
                n=len(candidates) if candidates is not None else len(next(iter(self.tables[t].values())))
                if not n:weight=0.;break
                index=int(rng.integers(n));row=int(candidates[index]) if candidates is not None else index
                weight*=n
                for c,axis in zip(cols,axes):
                    v=self.tables[t][c][row]
                    if not np.isfinite(v) or (axis in bound and v!=bound[axis]):weight=0.;break
                    bound[axis]=v
                if not weight:break
                if any(not np.isfinite(self.tables[t][c][row]) or not op(self.tables[t][c][row],v) for c,op,v in preds):weight=0.;break
            total+=weight
        return total/self.walks
