"""Fresh SKEW-2 CE/latency workers, isolated from the neighboring experiment.

Run coordinator under reproduction/benchmark_exclusive.py. A neighbor-held
acknowledgement is mandatory before any model or database job starts.
"""
import argparse
from contextlib import ExitStack,contextmanager
import ctypes as C
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import signal
import subprocess
import sys
import time
import traceback

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(HERE))
import data as dataset
sys.path.insert(0,str(ROOT/'synthetic_filter_shift'))
import costs as previous
import baselines
from adapters.local import Ours
from common import sql,query_text,qerror,full
from build_paths import native_library
from conditional_reference import read_packed,verify_summaries,HybridReference
from run import counts,exact_block
import numpy as np
import pandas as pd

METHODS=['spectral_block','spectral_cc','frequency_block','serial_voptimal_block','serial_voptimal_cc',*baselines.METHODS]
NATIVE=set(METHODS[:5])
COORDINATION=ROOT/'full_scale_benchmark/results/skew2_coordination_20261126.json'


def held():
    status=json.loads(COORDINATION.read_text())
    if status['status']!='held_at_safe_boundary':raise RuntimeError('Neighbor not safely held: '+status['status'])
    return status


@contextmanager
def private_server(directory,kind):
    """Own a new cluster, unique port and foreground server; never reuse peers."""
    import psycopg2
    from repro_paths import configure,settings,resolve
    configure();binary=resolve(settings()['tools']['xdb_bin' if kind=='xdb' else 'pg_bin'])
    port=55448 if kind=='xdb' else 55449
    cluster=directory/(kind+'_pgdata');control=(directory/(kind+'_control.log')).open('w')
    subprocess.run([str(binary/'initdb'),'-D',str(cluster),'-A','trust','--no-locale'],stdout=control,stderr=control,check=True)
    server_log=(directory/(kind+'_server.log')).open('w')
    child=subprocess.Popen([str(binary/'postgres'),'-D',str(cluster),'-k','/tmp','-p',str(port),'-h','127.0.0.1',
        '-c','shared_buffers=64MB'],stdout=server_log,stderr=server_log)
    try:
        dsn=f'dbname=postgres host=/tmp port={port}'
        for _ in range(150):
            if child.poll() is not None:raise RuntimeError((directory/(kind+'_server.log')).read_text())
            try:
                connection=psycopg2.connect(dsn);connection.close();break
            except psycopg2.OperationalError:time.sleep(.1)
        else:raise RuntimeError(kind+' server did not become ready')
        yield dsn
    finally:
        if child.poll() is None:
            child.send_signal(signal.SIGINT)
            try:child.wait(timeout=30)
            except subprocess.TimeoutExpired:child.kill();child.wait()
        server_log.close();control.close()


def construct(method,tables,domains,queries,directory,case,stack,record):
    if method in NATIVE:
        partition='serial_voptimal' if method.startswith('serial_') else 'frequency' if method=='frequency_block' else 'degree_preserved'
        sampling='conditional_budget' if method.endswith('_cc') else 'block'
        budget=None
        if sampling=='conditional_budget':
            sibling=directory.parent.parent/'spectral_block'
            completed=sorted(sibling.glob('attempt*/result.json'))
            baseline=json.loads(completed[-1].read_text());assert baseline['status']=='complete'
            budget=baseline['metrics']['transport_state_bytes']
        model=Ours(tables,domains,{},directory,dict(seed=case['seed'],partition_strategy=partition,
            sampling_strategy=sampling,rows_per_table=8192,preprocess_repeats=1,synopsis_budget_bytes=budget))
        model.metrics['transport_state_bytes']=model.metrics['serialized_state_bytes']
        state=directory/('synopsis.bin' if sampling=='conditional_budget' else 'synopsis.txt')
        files=[state]+([Path(str(state)+'.counts')] if sampling=='conditional_budget' else [])
        model.metrics.update(serialized_state_bytes=sum(p.stat().st_size for p in files),
            state_files={str(p):dict(bytes=p.stat().st_size,sha256=dataset.sha(p)) for p in files},
            state_size_kind='Opened text Block synopsis or packed CC plus counts; runtime cache separate')
        return model
    if method=='price':
        from adapters.price_original_shared import Estimator
        dsn=stack.enter_context(private_server(directory,'price'))
        os.environ['PRICE_SHARED_DATASET']='skew2';os.environ['PRICE_SHARED_PG_DSN']=dsn
        metadata=dict(abbrev={t:t for t in tables},col_type={t:dict(ctn=list(frame),dsct=['cohort','active'],PK=[]) for t,frame in tables.items()})
        path=directory/'abbrev_col_type.pkl';path.write_bytes(pickle.dumps(metadata,protocol=4))
        return Estimator(tables,domains,{},directory,dict(seed=case['seed'],column_metadata=str(path)))
    if method=='wanderjoin':
        from xdb_common import XDB
        dsn=stack.enter_context(private_server(directory,'xdb'))
        return XDB(tables,domains,{},directory,dict(seed=case['seed']),dsn=dsn,budget_ms=100,initial_samples=100)
    return baselines.construct(method,tables,domains,queries,directory,case['seed'],stack,record)


def independent_native(method,directory,tables,domains):
    if not method.endswith('_cc'):
        maps,sample=full.read_synopsis(directory/'synopsis.bin')
        assert len(maps['key'][2])==64
        return HybridReference(maps,sample,{},domains),maps,{}
    maps,sample=read_packed(directory/'synopsis.bin')
    block_name='serial_voptimal_block' if method.startswith('serial_') else 'spectral_block'
    sibling=directory.parent.parent/block_name
    source=sorted(sibling.glob('attempt*/result.json'))[-1].parent/'synopsis.bin'
    full_maps,_=full.read_synopsis(source)
    a,b,c=maps['key'];x,y,z=full_maps['key'];positions=np.searchsorted(x,a)
    np.testing.assert_array_equal(a,x[positions]);np.testing.assert_array_equal(b,y[positions]);np.testing.assert_array_equal(c,z)
    import duckdb
    with duckdb.connect() as db:
        db.execute('SET threads=1')
        for t,frame in tables.items():db.register(t,frame)
        summaries,evidence=verify_summaries(db,Path(str(directory/'synopsis.bin')+'.counts'),full_maps)
    return HybridReference(maps,sample,summaries,domains),full_maps,evidence


def worker(args):
    held();manifest=json.loads(Path(args.manifest).read_text());case=manifest['cases'][args.case]
    directory=Path(args.directory).resolve();directory.mkdir(parents=True,exist_ok=False)
    path=directory/'result.json'
    record=dict(case=args.case,configuration=case['id'],method=args.method,seed=case['seed'],rho=case['rho'],beta=case['beta'],
        status='building',rows=[],repeats=3,budgets_ms=([1,10,100] if args.method=='wanderjoin' else [None]),
        manifest_sha256=dataset.sha(args.manifest),driver_sha256=dataset.sha(__file__),
        baseline_helper_sha256=dataset.sha(baselines.__file__),numpy=np.__version__,python=sys.version,
        timing_scope='3 warm calls, common SQL frontend + adapter/backend; per-query medians; WJ median-of-three uses sum',
        neighbor_hold=held())
    dataset.save(path,record)
    np.random.seed(case['seed'])
    import random
    random.seed(case['seed'])
    try:
        tables={}
        for t,meta in case['tables'].items():
            frame=pd.read_csv(Path(args.manifest).resolve().parent/meta['path'],dtype=np.int64)
            assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==meta['array_sha256']
            tables[t]=frame
        domains={'key':[(t,'k') for t in tables]};specs=dataset.queries();queries=[dataset.ir(q) for q in specs]
        for q,old in zip(queries,case['rows']):
            assert sql(q)==old['sql'] and query_text(previous.compile_sql(old['sql']))==query_text(q)
        record['input_and_frontend_parity']=True
        with ExitStack() as stack:
            model=construct(args.method,tables,domains,queries,directory,case,stack,record)
            if hasattr(model,'close'):stack.callback(model.close)
            record.update(status='running',metrics=model.metrics);dataset.save(path,record)
            ref=maps=None
            if args.method in NATIVE:
                ref,maps,evidence=independent_native(args.method,directory,tables,domains)
                record['summary_sql_validation']=evidence
            budgets=record['budgets_ms']
            for qi,(old,query) in enumerate(zip(case['rows'],queries)):
                for budget in budgets[qi%len(budgets):]+budgets[:qi%len(budgets)]:
                    row=dict(query=qi,query_id=old['query_id'],sql=old['sql'],family=old['family'],join_tables=old['join_tables'],truth=old['truth'],
                        budget_ms=budget,error=None,observations=[])
                    if budget is not None:model.budget_ms=budget
                    try:
                        model.estimate(previous.compile_sql(old['sql']))
                        for _ in range(3):
                            start=time.perf_counter_ns();compiled=previous.compile_sql(old['sql']);parsed=time.perf_counter_ns()
                            value=float(model.estimate(compiled));finished=time.perf_counter_ns()
                            if not math.isfinite(value) or value<0:raise ValueError(('Invalid prediction',value))
                            row['observations'].append(dict(estimate=value,qerror=qerror(value,old['truth']),
                                frontend_seconds=(parsed-start)/1e9,ir_to_estimate_seconds=(finished-parsed)/1e9,
                                sql_to_estimate_seconds=(finished-start)/1e9))
                        if ref is not None:
                            expected,covered=ref.estimate(query);row['independent_estimate']=expected;row['summary_atoms']=covered
                            for o in row['observations']:np.testing.assert_allclose(o['estimate'],expected,rtol=1e-9,atol=1e-6)
                            row['full_count_estimate']=exact_block([counts(tables[t],p,2048) for t,_,_,p in query[0]],maps['key'])
                            if covered==len(query[0]):np.testing.assert_allclose(expected,row['full_count_estimate'],rtol=1e-9,atol=1e-6)
                        if hasattr(model,'statement'):row['transport_sql']=model.statement(query)
                    except NotImplementedError:row.update(status='unsupported',error=traceback.format_exc())
                    except Exception:row.update(status='failed',error=traceback.format_exc())
                    record['rows'].append(row);dataset.save(path,record)
            record.update(status='complete' if all(not r['error'] for r in record['rows']) else 'partial',metrics=model.metrics)
    except KeyboardInterrupt:record.update(status='interrupted',error='Interrupted; prior observations preserved')
    except Exception:record.update(status='setup_failed',error=traceback.format_exc())
    finally:dataset.save(path,record)
    from upstream_cleanup import close_training_pools
    close_training_pools();print(case['id'],args.method,record['status'],flush=True)
    return record['status']


def coordinate(args):
    hold=held();output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    manifest=json.loads(Path(args.manifest).read_text());jobs=[]
    if not (output/'coordination.json').exists():dataset.save(output/'coordination.json',hold)
    jobs_path=output/'jobs.json'
    if jobs_path.exists():jobs=json.loads(jobs_path.read_text())['jobs']
    native_sha=dataset.sha(native_library())
    try:
        for case in manifest['cases']:
            if args.cases is not None and case['case'] not in args.cases:continue
            for method in args.methods:
                held();assert dataset.sha(native_library())==native_sha
                parent=output/case['id']/method;previous_attempts=sorted(parent.glob('attempt*/result.json'))
                if previous_attempts:
                    old=json.loads(previous_attempts[-1].read_text())
                    if old['status'] in ('complete','partial'):
                        assert old['driver_sha256']==dataset.sha(__file__),'Changed driver: use fresh output'
                        assert old['manifest_sha256']==dataset.sha(args.manifest)
                        continue
                parent.mkdir(parents=True,exist_ok=True);directory=parent/f'attempt{len(list(parent.glob("attempt*")))+1:02d}'
                interpreter=str(ROOT/'full_scale_benchmark/reproduction/lp-env/bin/python') if method=='lpbound' else sys.executable
                command=[interpreter,str(Path(__file__)), '--method',method,'--case',str(case['case']),
                    '--directory',str(directory),'--manifest',str(Path(args.manifest).resolve())]
                log=parent/(directory.name+'.log');job=dict(case=case['case'],configuration=case['id'],method=method,
                    status='running',command=command,log=str(log),result=str(directory/'result.json'))
                jobs.append(job);dataset.save(jobs_path,dict(status='running',jobs=jobs));print('RUN',case['id'],method,flush=True)
                with log.open('w') as stream:
                    child=subprocess.Popen(command,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True,
                        env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/skew2_pycache',
                                 MPLCONFIGDIR='/tmp/skew2-mpl-cache',XDG_CACHE_HOME='/tmp/skew2-cache'))
                    try:job.update(exit_code=child.wait(timeout=args.job_timeout),status='finished')
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid,signal.SIGKILL);child.wait();job['status']='timeout'
                    except KeyboardInterrupt:
                        os.killpg(child.pid,signal.SIGINT)
                        try:child.wait(timeout=40)
                        except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
                        job['status']='interrupted';raise
                if (directory/'result.json').exists():job['model_status']=json.loads((directory/'result.json').read_text())['status']
                dataset.save(jobs_path,dict(status='running',jobs=jobs))
                if method==args.methods[-1]:
                    from reporting import report
                    report(output,Path(args.manifest),final=False)
    except KeyboardInterrupt:
        dataset.save(jobs_path,dict(status='interrupted',jobs=jobs));raise
    dataset.save(jobs_path,dict(status='complete',jobs=jobs))
    from reporting import report
    report(output,Path(args.manifest),final=args.cases is None and set(args.methods)==set(METHODS))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',default=str(ROOT/'datasets/SKEW-2/manifest.json'))
    p.add_argument('--output',default=str(HERE/'results_20261126'))
    p.add_argument('--methods',nargs='+',choices=METHODS,default=METHODS)
    p.add_argument('--cases',nargs='+',type=int);p.add_argument('--method',choices=METHODS)
    p.add_argument('--case',type=int);p.add_argument('--directory');p.add_argument('--job-timeout',type=int,default=600)
    args=p.parse_args()
    if args.method:
        status=worker(args);sys.stdout.flush();sys.stderr.flush();os._exit(0 if status in ('complete','partial') else 1)
    else:coordinate(args)
