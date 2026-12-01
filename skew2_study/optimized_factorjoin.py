"""Three-case SKEW-2 optimized FactorJoin supplement; run under shared lock."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUTPUT=HERE/'results_20261126'
SUPPLEMENT=OUTPUT/'factorjoin_optimized_supplement'
MANIFEST=ROOT/'datasets/SKEW-2/manifest.json'
ACK=ROOT/'full_scale_benchmark/results/skew2_optimized_coordination_20261126.json'
CASES=[4,12,20]


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def save(path,value):
    path=Path(path);temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temp.replace(path)
def held():
    ack=read(ACK);assert ack['status']=='held_at_safe_boundary',ack
    return ack


def worker(index,directory):
    held()
    sys.path.insert(0,str(HERE))
    import data
    sys.path.insert(0,str(ROOT/'synthetic_filter_shift'))
    import costs as previous
    import baselines
    import numpy as np
    import pandas as pd
    from common import sql,query_text,qerror
    from native_duckdb.factorjoin_optimized import install_training_compatibility,OptimizedBN
    case=read(MANIFEST)['cases'][index]
    assert index in CASES and case['rho']==.95 and case['beta']==.5
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=False)
    record=dict(method='factorjoin_optimized',case=index,configuration=case['id'],seed=case['seed'],rho=.95,beta=.5,
        status='building',rows=[],repeats=3,manifest_sha256=sha(MANIFEST),driver_sha256=sha(__file__),
        neighbor_hold=held(),source_hashes={str(p):sha(p) for p in [
            ROOT/'full_scale_benchmark/native_duckdb/factorjoin_optimized.py',
            ROOT/'full_scale_benchmark/reproduction/factorjoin_progressive.py',
            ROOT/'full_scale_benchmark/reproduction/original_transfer.py']})
    save(directory/'result.json',record)
    try:
        import random
        random.seed(case['seed']);np.random.seed(case['seed'])
        tables={}
        for t,meta in case['tables'].items():
            frame=pd.read_csv(MANIFEST.parent/meta['path'],dtype=np.int64)
            assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==meta['array_sha256']
            tables[t]=frame
        queries=[data.ir(q) for q in data.queries()]
        for query,old in zip(queries,case['rows']):
            assert sql(query)==old['sql'] and query_text(previous.compile_sql(old['sql']))==query_text(query)
        record['input_and_frontend_parity']=True
        os.environ['ORIGINAL_FACTORJOIN_BUCKET']='greedy';os.environ['ORIGINAL_FACTORJOIN_BINS']='100'
        _,compatibility=install_training_compatibility()
        with ExitStack() as stack:
            base=baselines.construct('factorjoin',tables,{'key':[(t,'k') for t in tables]},[],directory,case['seed'],stack,record)
            model=OptimizedBN(base)
            record['metrics']=dict(model.metrics,gbsa_degenerate_groups=compatibility,
                config='greedy100,2-dimensional, query-local parser/BN/intermediate-factor reuse',
                timing_scope='Common SQL frontend + estimate_subplans for the full-query mask only, including cache setup/teardown; no cross-call cache',
                subplans_per_call=1)
            record['status']='running'
            # Check same-model numerical parity and actual bridge SQL before timing.
            import duckdb
            from validate_baselines import grouped_sql
            transport=read(directory/'transport.json')
            extended=dict(tables,keydict=pd.DataFrame({'k':np.arange(2048)}))
            expected_values=[]
            with duckdb.connect() as db:
                db.execute('SET threads=1')
                for t,frame in extended.items():db.register(transport['tables'][t],frame.rename(columns=transport['columns'][t]))
                for query,old in zip(queries,case['rows']):
                    mask=(1<<len(query[0]))-1
                    expected=float(base.estimate(query))
                    value=model.estimate_subplans(query,[mask])[mask]
                    np.testing.assert_allclose(value,expected,rtol=1e-10,atol=1e-7)
                    assert int(db.execute(grouped_sql(base.statement(query))).fetchone()[0])==old['truth']
                    expected_values.append(expected)
            save(directory/'same_model_validation.json',dict(status='passed',queries=64,estimates=expected_values,
                scope='Untimed pre-measurement parity of optimized full-query API and uncached greedy100 model'))
            for query,old in zip(queries,case['rows']):
                mask=(1<<len(query[0]))-1
                row=dict(query=old['query'],query_id=old['query_id'],sql=old['sql'],family=old['family'],
                    join_tables=old['join_tables'],truth=old['truth'],budget_ms=None,error=None,observations=[])
                model.estimate_subplans(previous.compile_sql(old['sql']),[mask])
                for _ in range(3):
                    start=time.perf_counter_ns();compiled=previous.compile_sql(old['sql']);parsed=time.perf_counter_ns()
                    value=float(model.estimate_subplans(compiled,[mask])[mask]);finished=time.perf_counter_ns()
                    assert np.isfinite(value) and value>=0
                    row['observations'].append(dict(estimate=value,qerror=qerror(value,old['truth']),
                        frontend_seconds=(parsed-start)/1e9,ir_to_estimate_seconds=(finished-parsed)/1e9,
                        sql_to_estimate_seconds=(finished-start)/1e9))
                row['reuse_trace']=model.last_subplan_trace
                row['transport_sql']=base.statement(query)
                expected=expected_values[old['query']];row['uncached_same_model_estimate']=expected
                for obs in row['observations']:np.testing.assert_allclose(obs['estimate'],expected,rtol=1e-10,atol=1e-7)
                record['rows'].append(row);save(directory/'result.json',record)
            record['validation']=dict(status='passed',same_model_query_checks=64,bridge_sql_truth_checks=64)
            record['status']='complete'
    except BaseException:
        record.update(status='failed',error=traceback.format_exc())
    save(directory/'result.json',record)
    from upstream_cleanup import close_training_pools
    close_training_pools()
    print(case['id'],record['status'],record.get('error',''),flush=True)
    sys.stdout.flush();sys.stderr.flush();os._exit(0 if record['status']=='complete' else 1)


def coordinate():
    held();SUPPLEMENT.mkdir(exist_ok=True)
    original=SUPPLEMENT/'original_reports';original.mkdir(exist_ok=True)
    for p in [*OUTPUT.glob('*.md'),OUTPUT/'statistics.json',OUTPUT/'statistics.csv',OUTPUT/'validation.json']:
        target=original/p.name
        if not target.exists():shutil.copy2(p,target)
    save(SUPPLEMENT/'coordination.json',held())
    manifest=read(MANIFEST)
    for index in CASES:
        held();case=manifest['cases'][index];directory=SUPPLEMENT/case['id']
        if (directory/'result.json').exists():
            existing=read(directory/'result.json')
            assert existing['status']=='complete' and existing['driver_sha256']==sha(__file__),'Preserve incomplete attempt and use a fresh directory'
            continue
        print('RUN',case['id'],'factorjoin_optimized',flush=True)
        with (SUPPLEMENT/(case['id']+'.log')).open('w') as log:
            subprocess.run([sys.executable,str(Path(__file__)),'--case',str(index),'--directory',str(directory)],
                cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=600,
                env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/skew2_pycache',
                         MPLCONFIGDIR='/tmp/skew2-mpl-cache',XDG_CACHE_HOME='/tmp/skew2-cache'))
    baseline=read(original/'statistics.json')
    # Original evidence stays unchanged; the report adds only three new methods/cases.
    for name,digest in read(original/'validation.json')['source_hashes'].items():assert sha(name)==digest
    records=[read(SUPPLEMENT/manifest['cases'][i]['id']/'result.json') for i in CASES]
    assert all(r['status']=='complete' and r['validation']['status']=='passed' for r in records)
    save(SUPPLEMENT/'validation.json',dict(status='passed',cases=CASES,models=3,queries=192,
        timed_observations=576,same_model_observation_checks=576,bridge_sql_truth_checks=192,
        manifest_sha256=sha(MANIFEST),original_336_result_hashes_unchanged=True,
        result_hashes={r['configuration']:sha(SUPPLEMENT/r['configuration']/'result.json') for r in records}))
    sys.path.insert(0,str(HERE))
    from reporting import report
    report(OUTPUT,MANIFEST,final=True)
    current=read(OUTPUT/'statistics.json')
    assert [r for r in current['rows'] if r['method']!='factorjoin_optimized']==baseline['rows']
    assert len([r for r in current['rows'] if r['method']=='factorjoin_optimized'])==3*6
    print('SUPPLEMENT_COMPLETE: original statistics unchanged; optimized rows added for all three seeds',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case',type=int);parser.add_argument('--directory')
    args=parser.parse_args()
    if args.case is None:coordinate()
    else:worker(args.case,args.directory)
