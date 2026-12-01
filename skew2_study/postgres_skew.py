"""Standalone PostgreSQL 16 CE on SKEW; fresh private cluster, no indexes."""
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import traceback

HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
OUT=HERE/'results_20261126/postgres_supplement_20261127'
DATA=ROOT/'datasets/SKEW'
ACK=ROOT/'full_scale_benchmark/results/skew_prep_coordination_20261127.json'
PG=Path('/opt/homebrew/opt/postgresql@16/bin')
PORT=55450


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def save(path,value):
    temporary=path.with_suffix('.tmp');temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');temporary.replace(path)


@contextmanager
def server():
    import psycopg2
    cluster=OUT/'pgdata'
    with (OUT/'control.log').open('w') as log:
        subprocess.run([str(PG/'initdb'),'-D',str(cluster),'-A','trust','--no-locale'],stdout=log,stderr=log,check=True)
    log=(OUT/'server.log').open('w')
    process=subprocess.Popen([str(PG/'postgres'),'-D',str(cluster),'-k','/tmp','-h','',
        '-p',str(PORT),'-c','shared_buffers=64MB','-c','max_parallel_workers_per_gather=0','-c','jit=off'],stdout=log,stderr=log)
    dsn=f'dbname=postgres host=/tmp port={PORT}'
    try:
        for _ in range(150):
            if process.poll() is not None:raise RuntimeError((OUT/'server.log').read_text())
            try:
                connection=psycopg2.connect(dsn);connection.close();break
            except psycopg2.OperationalError:time.sleep(.1)
        else:raise RuntimeError('Private PostgreSQL did not start')
        yield dsn
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:process.wait(timeout=30)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        log.close()


def main():
    ack=read(ACK);assert ack['status']=='held_at_safe_boundary'
    OUT.mkdir(exist_ok=False)
    sys.path.insert(0,str(HERE));import data
    sys.path.insert(0,str(ROOT/'synthetic_filter_shift'));import costs as previous
    from common import sql,query_text,qerror
    from adapters.postgres import Estimator,postgres_sql
    from validate_baselines import grouped_sql
    import numpy as np
    import pandas as pd
    manifest=read(DATA/'manifest.json');source_manifest=ROOT/'datasets/SKEW-2/manifest.json'
    record=dict(dataset='SKEW',configuration='seed17_rho0.95_beta0.5',case=4,method='postgres',
        seed=17,rho=.95,beta=.5,status='building',rows=[],repeats=3,neighbor_hold=ack,
        manifest_sha256=sha(source_manifest),dataset_manifest_sha256=sha(DATA/'manifest.json'),driver_sha256=sha(__file__),
        adapter_sha256=sha(ROOT/'full_scale_benchmark/adapters/postgres.py'),postgres_binary_sha256=sha(PG/'postgres'))
    save(OUT/'result.json',record)
    try:
        tables={}
        for t,meta in manifest['tables'].items():
            assert sha(DATA/meta['path'])==meta['csv_sha256']
            tables[t]=pd.read_csv(DATA/meta['path'],dtype=np.int64)
        queries=[data.ir(q) for q in data.queries()]
        for query,old in zip(queries,manifest['rows']):
            assert sql(query)==old['sql'] and query_text(previous.compile_sql(old['sql']))==query_text(query)
        record['input_and_frontend_parity']=True
        with server() as dsn:
            os.environ['CARDEST_POSTGRES_PG_DSN']=dsn
            model=Estimator(tables,{'key':[(t,'k') for t in tables]},{},OUT,dict(seed=17))
            try:
                record['metrics']=model.metrics;assert 'PostgreSQL 16.15' in model.metrics['postgres_version']
                with model.pg.cursor() as cur:
                    cur.execute('SELECT COUNT(*) FROM pg_indexes WHERE schemaname=%s',(model.schema,));assert cur.fetchone()[0]==0
                    cur.execute('SELECT COUNT(*) FROM pg_statistic_ext e JOIN pg_namespace n ON n.oid=e.stxnamespace WHERE n.nspname=%s',(model.schema,));assert cur.fetchone()[0]==0
                    cur.execute('SELECT COUNT(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname=%s',(model.schema,));assert cur.fetchone()[0]==0
                record['status']='running'
                for query,old in zip(queries,manifest['rows']):
                    row=dict(query=old['query'],query_id=old['query_id'],sql=old['sql'],truth=old['truth'],
                        family=old['family'],join_tables=old['join_tables'],budget_ms=None,error=None,observations=[])
                    model.estimate(previous.compile_sql(old['sql']))
                    for _ in range(3):
                        start=time.perf_counter_ns();compiled=previous.compile_sql(old['sql']);parsed=time.perf_counter_ns()
                        value=float(model.estimate(compiled));finished=time.perf_counter_ns()
                        assert math.isfinite(value) and value>=0
                        row['observations'].append(dict(estimate=value,qerror=qerror(value,old['truth']),
                            frontend_seconds=(parsed-start)/1e9,ir_to_estimate_seconds=(finished-parsed)/1e9,
                            sql_to_estimate_seconds=(finished-start)/1e9))
                    row['explained_sql']=postgres_sql(query)
                    record['rows'].append(row);save(OUT/'result.json',record)
                # Validate the actual typed SQL with grouped bag joins in PostgreSQL, outside CE timing.
                with model.pg.cursor() as cur:
                    for row in record['rows']:
                        cur.execute(grouped_sql(row['explained_sql']));assert int(cur.fetchone()[0])==row['truth']
                        row['transport_truth_verified']=True
                record['validation']=dict(status='passed',typed_sql_truth_checks=64,source_rows_verified=True,
                    no_indexes_or_constraints=True,no_extended_statistics=True)
            finally:
                model.close();record['metrics']=model.metrics
            assert model.metrics['statistics_stable_across_campaign']
            record['status']='complete'
    except BaseException:record.update(status='failed',error=traceback.format_exc())
    save(OUT/'result.json',record)
    assert not (OUT/'pgdata/postmaster.pid').exists()
    if record['status']!='complete':raise RuntimeError(record['error'])
    save(OUT/'validation.json',dict(status='passed',queries=64,timed_observations=192,typed_sql_truth_checks=64,
        statistics_stable=True,private_server_stopped=True,result_sha256=sha(OUT/'result.json'),
        manifest_sha256=sha(source_manifest),dataset_manifest_sha256=sha(DATA/'manifest.json')))
    print('VALIDATED PostgreSQL 16.15 SKEW: 64/64 queries, 192 observations, stable statistics, private server stopped',flush=True)


if __name__=='__main__':main()
