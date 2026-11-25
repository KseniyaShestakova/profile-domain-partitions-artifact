"""Audit pinned source, native-operator transport parity, and saved measurements."""
import os
for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[key]='1'
import argparse
import hashlib
import json
import math
import pickle
import platform
import statistics
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from adapters.tkhist import Estimator,COMMIT,UPSTREAM,imports,save_json
from common import DATASETS,QUERY_COUNTS,qerror
import numpy as np
import pandas as pd

def source_audit():
    head=subprocess.check_output(['git','-C',str(UPSTREAM),'rev-parse','HEAD'],text=True).strip()
    assert head==COMMIT
    changes=subprocess.check_output(['git','-C',str(UPSTREAM),'diff','HEAD','--'],text=True)
    assert not changes,'Upstream source changed'
    return {str(p.relative_to(UPSTREAM)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((UPSTREAM/'joins').rglob('*.py'))}

def parity():
    tables={'a':pd.DataFrame({'id':[1,2,3,4,5,6,7,8], 'v':[2,2,3,3,4,4,5,5]}),
            'b':pd.DataFrame({'fk':[1,1,2,3,4,5,6,7,8], 'altfk':[8,7,6,5,4,3,2,1,1], 'id':list(range(1,10)), 'w':[1,2,1,2,1,2,1,2,1]}),
            'c':pd.DataFrame({'fk':list(range(1,10))})}
    queries=[([('a',[],[],[('v',np.greater_equal,3)])],[],[]),
             ([('a',['id'],[0],[('v',np.greater_equal,3)]),('b',['fk'],[0],[])],['d'],[2]),
             ([('a',['id'],[0],[('v',np.less_equal,4)]),('b',['fk'],[0],[('w',np.equal,1)])],['d'],[2])]
    estimator=Estimator(tables,{'d':[('a','id'),('b','fk'),('b','altfk')],'e':[('b','id'),('c','fk')]},queries,grid=5,topk=2)
    assert not estimator.failures,estimator.failures
    assert estimator.training_paths==[[('a','id'),('b','fk')],[('b','id'),('c','fk')]]
    assert all(len({t for t,c in path})==len(path) for path in estimator.training_paths)
    from joins.engine_topk import EngineTopK
    engine=object.__new__(EngineTopK);engine.models=estimator.models
    sqls=['SELECT COUNT(*) FROM a a WHERE a.v >= 3',
          'SELECT COUNT(*) FROM a a, b b WHERE a.id = b.fk AND a.v >= 3',
          'SELECT COUNT(*) FROM a a, b b WHERE a.id = b.fk AND a.v <= 4 AND b.w = 1']
    comparisons=[]
    restored=pickle.loads(pickle.dumps(estimator,pickle.HIGHEST_PROTOCOL))
    for query,sql in zip(queries,sqls):
        expected=float(engine.query(sql));actual=estimator.estimate(query)
        assert math.isfinite(actual) and actual>=0
        assert math.isclose(actual,expected,rel_tol=1e-12),(sql,expected,actual)
        assert restored.estimate(query)==actual
        comparisons.append(dict(sql=sql,upstream=expected,transport=actual))
    chain=([('a',['id'],[0],[]),('b',['fk','id'],[0,1],[]),('c',['fk'],[1],[])],['d','e'],[2,2])
    statement='SELECT COUNT(*) FROM a a, b b, c c WHERE a.id = b.fk AND b.id = c.fk'
    native=float(engine.query(statement));actual=estimator.estimate(chain)
    assert math.isclose(actual,native*91976/len(tables['b']),rel_tol=1e-12)
    comparisons.append(dict(sql=statement,native_divisor=91976,supplied_bridge_rows=len(tables['b']),upstream=native,transport=actual))
    filtered_chain=([('a',['id'],[0],[]),('b',['fk','id'],[0,1],[('w',np.equal,1)]),('c',['fk'],[1],[])],['d','e'],[2,2])
    statement+=' AND b.w = 1'
    native=float(engine.query(statement));actual=estimator.estimate(filtered_chain)
    assert math.isclose(actual,native*91976/len(tables['b']),rel_tol=1e-12)
    comparisons.append(dict(sql=statement,native_divisor=91976,supplied_bridge_rows=len(tables['b']),upstream=native,transport=actual))
    try:estimator.estimate((queries[1][0],['d','other','third'],[2,2,2]))
    except NotImplementedError:pass
    else:raise AssertionError('Multi-domain guard absent')
    return comparisons

def validate(output):
    sources=source_audit();checks=parity();records=[]
    frozen=json.loads((ROOT/'full_scale_benchmark/server/manifest.json').read_text())
    for name in DATASETS:
        path=output/name/'tkhist/result.json';d=json.loads(path.read_text())
        assert d['status']=='complete' and d['upstream_commit']==COMMIT
        assert d['configuration']['grid']==200 and d['configuration']['topk']==10
        assert d['configuration']['dominant_items']==4000
        assert all(len({t for t,c in path})==len(path) for path in d['training_paths'])
        if name=='stats':assert len(d['training_paths'])==3
        if name.startswith('imdb'):assert len(d['training_paths'])==1 and len(d['training_paths'][0])==6
        assert len(d['rows'])==d['total_query_count']==QUERY_COUNTS[name]
        assert [dict(index=r['index'],sql=r['sql'],truth=r['truth']) for r in d['rows']]==frozen['datasets'][name]['queries']
        for source,digest in d['implementation_hashes'].items():
            p=ROOT/'full_scale_benchmark'/('adapters/tkhist.py' if source.endswith('/adapters/tkhist.py') else 'reproduction/run_tkhist.py')
            assert hashlib.sha256(p.read_bytes()).hexdigest()==digest
        assert hashlib.sha256(Path(d['inference_state_path']).read_bytes()).hexdigest()==d['inference_state_sha256']
        for r in d['rows']:
            if r['estimate'] is None:assert r['error'];continue
            assert math.isfinite(r['estimate']) and r['estimate']>=0
            assert len(r['estimation_values'])==len(r['estimation_timings'])==len(r['end_to_end'])==3
            assert all(math.isfinite(v) and v>=0 for v in r['estimation_values']+r['estimation_timings'])
            assert r['estimate']==statistics.median(r['estimation_values'])
            assert r['estimation_seconds']==statistics.median(r['estimation_timings'])
            assert math.isclose(r['qerror'],qerror(r['estimate'],r['truth']))
            for e in r['end_to_end']:
                if e['status']=='ok':assert e['total_seconds']>=0 and e['order']
                else:assert e['error']
        records.append(dict(dataset=name,result_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),coverage=d['coverage']))
    from importlib.metadata import version
    environment=dict(python=sys.version,platform=platform.platform(),packages={p:version(p) for p in ('numpy','pandas','scipy','torch','KDEpy','normflows','sqlparse','duckdb','matplotlib')})
    save_json(output/'validation.json',dict(status='passed',upstream_commit=COMMIT,upstream_sources=sources,transport_parity=checks,environment=environment,datasets=records))
    print('TKHist audit passed: pinned source, native transport, 618 identities, repetitions and checksums')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--parity-only',action='store_true');a=p.parse_args()
    if a.parity_only:
        sources=source_audit();checks=parity()
        save_json(a.output.resolve()/'transport_parity.json',dict(status='passed',upstream_commit=COMMIT,upstream_sources=sources,transport_parity=checks))
        print('TKHist native transport and reload parity passed')
    else:validate(a.output.resolve())
