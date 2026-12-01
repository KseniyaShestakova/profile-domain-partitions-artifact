"""Exclusive true-cardinality/CC/native DuckDB comparison on four frozen datasets."""
import argparse
from collections import Counter
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import statistics
import subprocess
import sys
import tarfile
import time
import traceback

from contracts import ROOT,HERE,VARIANTS,digest,exact_integer,save,sha


def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()


def environment(args):
    for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMBA_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[key]='1'
    os.environ.update(PYTHONHASHSEED='0',CARDEST_BUILD_DIR=str(args.build_dir.resolve()),
        CARDEST_REPRO_CONFIG=str(ROOT/'.server/reproduction.json'),CARDEST_NATIVE_DUCKDB_LIBRARY=str(args.library.resolve()))
    sys.path[:0]=[str(HERE),str(ROOT/'full_scale_benchmark'),str(ROOT/'full_scale_benchmark/reproduction'),str(ROOT/'full_scale_benchmark/server_native_duckdb')]


def preflight(args):
    package=json.loads((HERE/'manifest.json').read_text())
    for row in package['files']:
        if sha(ROOT/row['path'])!=row['sha256']:raise ValueError('Oracle package integrity failure: '+row['path'])
    registry=json.loads((HERE/'registry.json').read_text());base_path=ROOT/registry['base_manifest_path']
    if sha(base_path)!=registry['base_manifest_sha256']:raise ValueError('Main campaign changed since oracle package freeze')
    base=json.loads(base_path.read_text())
    from protocol import audit
    audit(base)
    if not args.library.is_file():raise FileNotFoundError(args.library)
    built=json.loads((args.library.parent/'build_manifest.json').read_text())
    if sha(args.library)!=built['library_sha256']:raise ValueError('Native binary changed')
    if not args.local_smoke and built['integration_sources']!=registry['integration_sources']:raise ValueError('Different native integration build')
    if args.local_smoke and (args.limit!=2 or args.dataset!=['skew'] or args.stop_after):raise ValueError('Local smoke must be SKEW-only, limit2, without shutdown')
    return registry,base


def dataset_fingerprint(tables,registry,dataset):
    hashes={}
    for table,frame in tables.items():
        h=hashlib.sha256()
        for column in frame:
            values=frame[column].to_numpy()
            if values.dtype.hasobject:raise ValueError('Non-numeric input column: '+table+'.'+column)
            h.update(json.dumps([column,str(values.dtype),len(values)]).encode());h.update(values.tobytes())
        hashes[table]=h.hexdigest()
    return digest(dict(dataset=dataset,tables=hashes,source=registry['base_manifest_sha256'])),hashes


def index_database(db,dataset):
    from native_duckdb.indexed_executor import build_indexes
    if dataset!='skew':return build_indexes(db,dataset,'pk_fk')
    indexes=[]
    for table in ('r','s','t'):
        name='cardest_join_'+table+'_k';db.query('CREATE INDEX "'+name+'" ON "'+table+'"("k")');indexes.append(dict(name=name,table=table,column='k',unique=False))
    actual=db.query('SELECT index_name,table_name,is_unique FROM duckdb_indexes() ORDER BY index_name')
    assert actual==[(i['name'],i['table'],'false') for i in indexes]
    return dict(mode='pk_fk',catalog_verified=True,indexes=indexes,note='Nonunique ART on repeated SKEW join keys; no invented PK/FK')


def run_dataset(args,registry,base,dataset):
    import numpy as np
    import duckdb
    from common import full,sql,subset
    from optimizer import connected
    import native_optimizer as native
    from harness import load_skew,compact
    from adapters.local import Ours
    from counts import ExactCounts,load_published
    from measure import sample
    home=args.output/dataset;home.mkdir(parents=True,exist_ok=True)
    dataset_state=home/'status.json'
    if dataset_state.exists():
        prior=json.loads(dataset_state.read_text())
        if prior.get('status') in ('complete','complete_with_timeouts'):
            for item in prior['query_files']:
                if sha(home/item['path'])!=item['sha256']:raise ValueError('Completed query changed during resume')
            print('Retained completed dataset',dataset,flush=True);return
    save(dataset_state,dict(status='loading',updated_utc=now()))
    db=original=model=counter=None
    try:
        if dataset=='skew':tables,domains,queries,compiled=load_skew(base)
        else:tables,domains,queries,compiled,*_=full.bench.study.load(dataset)
        identities=[dict(index=i,sql=sql(q),truth=int(queries[i]['truth'])) for i,q in enumerate(compiled)]
        if identities!=registry['datasets'][dataset]['queries']:raise ValueError('Frozen workload differs')
        fingerprint,table_hashes=dataset_fingerprint(tables,registry,dataset)
        limit=args.limit or len(compiled);compiled=compiled[:limit];identities=identities[:limit]
        save(home/'data_identity.json',dict(fingerprint=fingerprint,table_hashes=table_hashes,rows={t:len(f) for t,f in tables.items()}))
        original=duckdb.connect();original.execute('SET threads=1');original.execute("SET memory_limit='8GB'")
        for table,frame in tables.items():
            original.register('frame',frame);original.execute('CREATE TABLE "'+table+'" AS SELECT * FROM frame');original.unregister('frame')
        original.execute('ANALYZE');db=native.connection(original)
        published=load_published(HERE/'published_counts.json.gz')
        counter=ExactCounts(db,args.count_cache/fingerprint,fingerprint,published,args.count_timeout)
        oracle_maps=[];receipts=[];count_started=time.perf_counter()
        for identity,query in zip(identities,compiled):
            values={};evidence=[]
            masks=sorted((m for m in range(1,1<<len(query[0])) if connected(query,m)),key=lambda m:(bin(m).count('1'),m))
            for mask in masks:
                sub=subset(query,mask);tables_key=tuple(sorted(a[0] for a in sub[0]));root=identity['truth'] if mask==(1<<len(query[0]))-1 else None
                count,receipt=counter.count(sub,root);values[tables_key]=float(exact_integer(count));evidence.append(receipt)
                save(home/'count_status.json',dict(status='running',query=identity['index'],completed_subplans=len(evidence),required_subplans=len(masks),updated_utc=now()))
            oracle_maps.append(values);receipts+=evidence
            save(home/'oracle_queries'/('%03d.json'%identity['index']),dict(**identity,values=[dict(tables=k,cardinality=int(v)) for k,v in values.items()],receipts=evidence))
            print('ORACLE COUNTS',dataset,identity['index'],len(values),flush=True)
        counter.close();counter=None
        save(home/'count_status.json',dict(status='complete',queries=len(compiled),requests=len(receipts),sources=dict(Counter(r['source'] for r in receipts)),cache_hits=sum(r['cache_hit'] for r in receipts),wall_seconds=time.perf_counter()-count_started,updated_utc=now()))
        db.metadata['index_treatment']=index_database(db,dataset)
        random.seed(17);np.random.seed(17)
        config=dict(registry['conditional_jobs'][dataset]['configuration']);config.update(dataset=dataset,db=original,preprocess_repeats=0)
        config['table_rows']=dict(config.get('table_rows',{}));config['table_rows'].update(dict(x.split('=',1) for x in config.get('table_sample_rows',[])))
        # A new model build per invocation; immutable previous model directories
        # preserve resume provenance instead of overwriting an earlier state.
        builds=home/'cc_models';builds.mkdir(exist_ok=True);model_dir=builds/('%03d'%(len(list(builds.iterdir()))+1));model_dir.mkdir()
        tick=time.perf_counter();model=Ours(tables,domains,{},model_dir,config);compact(model,model_dir,domains)
        save(model_dir/'metrics.json',dict(metrics=model.metrics,construction_load_seconds=time.perf_counter()-tick))
        for identity,query,oracle in zip(identities,compiled,oracle_maps):
            index=identity['index'];path=home/'queries'/('%03d.json'%index)
            if path.exists():
                row=json.loads(path.read_text())
                if row['sql']!=identity['sql'] or row['truth']!=identity['truth'] or row['fingerprint']!=fingerprint:raise ValueError('Resume query/data mismatch')
            else:row=dict(**identity,fingerprint=fingerprint,variants={v:dict(warmups=[],timings=[]) for v in VARIANTS})
            for repetition in (-1,0,1,2):
                offset=(index+(0 if repetition<0 else repetition))%3;order=VARIANTS[offset:]+VARIANTS[:offset]
                for method in order:
                    bucket=row['variants'][method]['warmups' if repetition<0 else 'timings']
                    if any(s['repetition']==repetition for s in bucket):continue
                    tick=time.perf_counter()
                    values=oracle if method=='oracle' else native.estimates_for(query,model) if method=='conditional' else {}
                    generation=time.perf_counter()-tick
                    result=sample(db,identity['sql'],values,identity['truth'],120)
                    result.update(repetition=repetition,timed=repetition>=0,variant=method,map_generation_seconds=generation,
                        oracle_counting_is_offline=method=='oracle',cc_model_metrics=str(model_dir/'metrics.json') if method=='conditional' else None)
                    bucket.append(result);save(path,row)
                    save(dataset_state,dict(status='timing',query=index,variant=method,repetition=repetition,updated_utc=now()))
            if args.profiles:
                for method in VARIANTS:
                    if 'profile' in row['variants'][method]:continue
                    samples=row['variants'][method]['timings'];successful=[s for s in samples if s['status']=='ok']
                    if not successful:
                        row['variants'][method]['profile']=dict(status='unavailable',reason='No successful timed repetition; selected EXPLAIN plan remains saved')
                    else:
                        representative=sorted(successful,key=lambda s:s['execution_seconds'])[len(successful)//2]
                        values={tuple(s['tables']):s['estimate'] for s in representative['injected_estimates']}
                        target=home/'profiles'/('%03d_%s.json'%(index,method));target.parent.mkdir(exist_ok=True)
                        row['variants'][method]['profile']=sample(db,identity['sql'],values,identity['truth'],120,target)
                    save(path,row)
            print('ORACLE TIMINGS',dataset,index,{v:[s['status'] for s in row['variants'][v]['timings']] for v in VARIANTS},flush=True)
            from report import summarize
            summarize(args.output,registry)
        issues=[]
        for identity in identities:
            row=json.loads((home/'queries'/('%03d.json'%identity['index'])).read_text())
            for method in VARIANTS:
                v=row['variants'][method]
                if len(v['warmups'])!=1 or len(v['timings'])!=3:raise ValueError('Incomplete warmup/timing coverage')
                for s in v['warmups']+v['timings']:
                    if s['status']!='ok':
                        if not s.get('timed_out'):raise ValueError('Non-timeout query failure: '+s.get('error',''))
                        issues.append(dict(query=identity['index'],variant=method,repetition=s['repetition'],timed_out=True))
                    elif not s['truth_verified'] or s['native_engine']['threads']!=1:raise ValueError('Invalid successful execution')
                if args.profiles and any(s['status']=='ok' for s in v['timings']):
                    if v.get('profile',{}).get('status')!='ok':raise ValueError('Runtime profile failed for successful query')
        save(dataset_state,dict(status='complete_with_timeouts' if issues else 'complete',queries=len(identities),issues=issues,query_files=[dict(path=str(p.relative_to(home)),sha256=sha(p)) for p in sorted((home/'queries').glob('*.json'))],updated_utc=now()))
    finally:
        if counter:counter.close()
        if model:model.close()
        for connection in list(native._connections.values()):connection.close()
        native._connections.clear()
        if original:original.close()


def archive_and_stop(args,registry):
    if args.limit:raise ValueError('Smoke output must not stop the instance')
    stamp=args.output.name;archive=Path.home()/('cardinality-'+stamp+'-results.tar.gz')
    size=sum(p.stat().st_size for directory in (args.output,args.count_cache,HERE) for p in directory.rglob('*') if p.is_file() and not p.is_symlink())
    if shutil.disk_usage(Path.home()).free<size+2*(1024**3):raise OSError('Insufficient space to archive safely; original results remain intact')
    if archive.exists():raise FileExistsError('Preserve prior archives: '+str(archive))
    inventory=[]
    for path in args.output.rglob('*.json'):inventory.append(dict(path=str(path.relative_to(args.output)),sha256=sha(path)))
    for path in args.count_cache.rglob('*.json'):
        if sha(path)!=path.with_suffix('.sha256').read_text().strip():raise ValueError('Count cache failed archive validation')
    save(args.output/'completion_inventory.json',dict(files=inventory,created_utc=now()))
    with archive.open('xb') as destination:
        with tarfile.open(fileobj=destination,mode='w:gz',compresslevel=1) as tar:
            tar.add(args.output,arcname='ce/server_runs/'+stamp)
            tar.add(args.count_cache,arcname='ce/server_runs/oracle_count_cache')
            tar.add(HERE,arcname='ce/full_scale_benchmark/server_oracle',filter=lambda info:None if '__pycache__' in info.name else info)
    os.sync()
    checksum=sha(archive);archive.with_suffix('.gz.sha256').write_text(checksum+'  '+archive.name+'\n')
    if sha(archive)!=checksum:raise ValueError('Archive failed read-back digest check')
    receipt=dict(archive=str(archive),name=archive.name,sha256=checksum,bytes=archive.stat().st_size,ready_utc=now(),main_result_root=str(args.output),all_original_results_preserved=True)
    save(ROOT.parent/'ce-control/oracle-results-ready.json',receipt)
    if args.stop_after:
        config=json.loads((ROOT.parent/'ce-control/auto-stop-config.json').read_text());assert config['shutdown_behavior_confirmed']=='stop'
        sys.path.insert(0,str(ROOT.parent/'ce-control'));from auto_stop_when_done import verify_instance
        verify_instance();os.sync();subprocess.run(['sudo','-n','/usr/sbin/shutdown','-h','+2','Oracle results archived and validated'],check=True)
        receipt['shutdown_scheduled']=True;save(ROOT.parent/'ce-control/oracle-results-ready.json',receipt)
    return receipt


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,default=ROOT/'server_runs/oracle_cardinalities')
    p.add_argument('--count-cache',type=Path,default=ROOT/'server_runs/oracle_count_cache');p.add_argument('--dataset',action='append')
    p.add_argument('--limit',type=int,default=0);p.add_argument('--count-timeout',type=int,default=900);p.add_argument('--preflight',action='store_true')
    p.add_argument('--library',type=Path,default=ROOT/'.server/duckdb-build/src/libduckdb.so');p.add_argument('--build-dir',type=Path,default=ROOT/'.server/build')
    p.add_argument('--no-profiles',dest='profiles',action='store_false');p.add_argument('--local-smoke',action='store_true');p.add_argument('--archive',action='store_true');p.add_argument('--stop-after',action='store_true')
    args=p.parse_args();args.output=args.output.resolve();args.count_cache=args.count_cache.resolve()
    if args.limit<0 or args.count_timeout<=0:p.error('Invalid limits')
    environment(args);registry,base=preflight(args)
    if args.preflight:print('Oracle package, original inputs, native binary verified. No counting or timing executed.');return 0
    if args.stop_after and (args.limit or not args.archive or args.dataset or not args.profiles):p.error('Automatic stop requires full four-dataset run, profiles and archive')
    args.output.mkdir(parents=True,exist_ok=True)
    configuration=dict(registry_sha256=sha(HERE/'registry.json'),package_sha256=sha(HERE/'manifest.json'),limit=args.limit,datasets=args.dataset or list(registry['datasets']),profiles=args.profiles,library_sha256=sha(args.library),count_timeout=args.count_timeout)
    config_path=args.output/'configuration.json'
    if config_path.exists() and json.loads(config_path.read_text())!=configuration:raise ValueError('Output configuration differs; use a fresh output root')
    save(config_path,configuration)
    state=dict(status='waiting_for_lock',created_utc=now(),exclusive_machine=True,threads=1,datasets=configuration['datasets'],finished=[])
    save(args.output/'status.json',state)
    lock=ROOT/'full_scale_benchmark/results/benchmark_machine.lock';lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open('a') as held:
        fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
        failed=[]
        for dataset in configuration['datasets']:
            state.update(status='running',dataset=dataset,updated_utc=now());save(args.output/'status.json',state)
            try:
                run_dataset(args,registry,base,dataset);state['finished'].append(dataset)
            except Exception:
                error=traceback.format_exc();save(args.output/dataset/'status.json',dict(status='failed',error=error,updated_utc=now()));failed.append(dataset);print(error,flush=True)
        state.update(status='failed' if failed else 'complete',failed_datasets=failed,updated_utc=now());save(args.output/'status.json',state)
        from report import summarize
        summarize(args.output,registry)
        if not failed and args.archive:state['archive']=archive_and_stop(args,registry);save(args.output/'status.json',state)
        return 1 if failed else 0


if __name__=='__main__':raise SystemExit(main())
