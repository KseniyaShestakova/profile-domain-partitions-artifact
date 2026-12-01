"""Deferred, exclusive Table 4--6 campaign. No measurement before predecessor completes."""
import argparse
import ctypes as C
import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PROTOCOL = HERE/'protocol.json'


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
    temporary.replace(path)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(8<<20),b''):
            h.update(chunk)
    return h.hexdigest()


def preflight():
    payload = read(HERE/'payload.json')
    for name, digest in payload.items():
        assert sha(ROOT/name)==digest, name
    protocol = read(PROTOCOL)
    manifest = ROOT/'full_scale_benchmark/server_native_duckdb/manifest.json'
    assert sha(manifest)==protocol['current_campaign_manifest_sha256']
    base = read(manifest)
    assert set(protocol['datasets'])==set(base['datasets'])
    for name in ('cardest_preprocess_benchmark','cardest_compact','libcardest_native.so'):
        assert (ROOT/'.server/build'/name).is_file(), name
    assert (ROOT/'.server/legacy/bin/python').is_file()
    return protocol, base


def environment():
    os.environ.update(CARDEST_BUILD_DIR=str(ROOT/'.server/build'),
                      CARDEST_REPRO_CONFIG=str(ROOT/'.server/reproduction.json'),PYTHONHASHSEED='0',
                      CARDEST_NATIVE_DUCKDB_LIBRARY=str(ROOT/'.server/duckdb-build/src/libduckdb.so'),
                      CARDEST_NATIVE_MANIFEST=str(ROOT/'full_scale_benchmark/server_native_duckdb/manifest.json'),
                      CARDEST_NATIVE_LIMIT='0')
    for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS',
                 'NUMBA_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):
        os.environ[name]='1'


def dataset_inputs(dataset, baseline):
    sys.path[:0] = [str(ROOT/'full_scale_benchmark'),str(ROOT/'full_scale_benchmark/reproduction'),
                    str(ROOT/'full_scale_benchmark/server_native_duckdb')]
    from common import full, sql
    if dataset=='skew':
        from harness import load_skew
        values = load_skew(baseline)
    else:
        values = full.bench.study.load(dataset)
    tables, domains, queries, compiled, *_ = values
    identities = [dict(index=i,sql=sql(q),truth=int(queries[i]['truth'])) for i,q in enumerate(compiled)]
    assert identities==baseline['datasets'][dataset]['queries'], 'Follow-up workload differs'
    return values, identities


def partition_worker(args, protocol, baseline):
    values, identities = dataset_inputs(args.dataset,baseline)
    import partition_worker as original
    original.DATASETS=tuple(protocol['datasets'])
    original.QUERY_COUNTS=dict(original.QUERY_COUNTS,skew=64)
    original.full.bench.study.load=lambda dataset: values if dataset==args.dataset else None
    config = argparse.Namespace(dataset=args.dataset,output=str(args.output/'partitions'),
        strategies=[args.strategy],rows=8192,seed=17,repeats=7,build_repeats=2,budget_source=str(PROTOCOL))
    code = original.worker(config)
    path = args.output/'partitions'/args.dataset/args.strategy/'result.json'
    result = read(path)
    assert [{k:r[k] for k in ('index','sql','truth')} for r in result['rows']]==identities
    assert result['status']=='complete' and len(result['native_builds'])==3
    assert all(r['reference_verified'] and len(r['ce_seconds'])==7 for r in result['rows'])
    return code


def frequency_worker(args, protocol, baseline):
    _, identities = dataset_inputs(args.dataset,baseline)
    import count_providers_ten_seeds as original
    from common import full
    from conditional_reference import verify_summaries
    import native_api as native
    import duckdb
    original.DATASETS=('stats','imdb_1pct','imdb_full','financial','skew')
    original.INITIAL_CAPS['skew']=10000
    source = args.output/'partitions'/args.dataset/'source.bin'
    reference = source.parent/'degree_preserved/partition_reference.bin'
    maps, _ = full.read_synopsis(reference)
    roles = original.roles_from_fixture(source)
    dsdir = args.output/'frequency'/args.dataset
    dsdir.mkdir(parents=True,exist_ok=True)
    role_file = dsdir/'roles.txt'
    role_file.write_text(str(len(roles))+'\n'+'\n'.join(json.dumps(d)+' '+str(len(rs))+'\n'+
        '\n'.join(json.dumps(t)+' '+json.dumps(c) for t,c in rs) for d,rs in roles.items())+'\n')
    native.lib.ce_session_open.argtypes=[C.c_char_p,C.POINTER(C.c_void_p)]
    native.lib.ce_session_open.restype=C.c_int
    native.lib.ce_session_estimate.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_estimate.restype=C.c_int
    native.lib.ce_session_close.argtypes=[C.c_void_p]
    native.lib.ce_session_close.restype=None
    hashes = dict(read(HERE/'payload.json'))
    from build_paths import executable,native_library
    for p in (executable('cardest_preprocess_benchmark'),executable('cardest_compact'),native_library()):
        hashes[str(p.relative_to(ROOT))]=sha(p)
    out = dsdir/str(args.seed)
    result = original.run_seed(args.dataset,args.seed,protocol['sampling_seeds'].index(args.seed),
        out,source,roles,role_file,protocol['datasets'][args.dataset]['budget_bytes'],maps,identities,hashes)
    assert result['status']=='complete'
    # Extra untimed SQL check of the seed's exact summaries.
    values, _ = dataset_inputs(args.dataset,baseline)
    with duckdb.connect() as db:
        db.execute('SET threads=1')
        for table,frame in values[0].items():
            db.register(table,frame)
        _, evidence = verify_summaries(db,Path(result['final_builds']['conditional']['state']+'.counts'),maps)
    save(out/'sql_summary_validation.json',evidence)
    return 0


def quantile(values,p):
    values=sorted(values);at=(len(values)-1)*p;lo=int(at);hi=min(lo+1,len(values)-1)
    return values[lo]+(values[hi]-values[lo])*(at-lo)


def report(output,protocol):
    partitions, frequency = [], []
    for path in sorted((output/'partitions').glob('*/*/result.json')):
        r=read(path)
        if r['status']!='complete':continue
        q=[x['qerror'] for x in r['rows']]
        builds=r['native_builds']
        partitions.append(dict(dataset=r['dataset'],strategy=r['strategy'],queries=len(q),
            mean_ce_ms=statistics.mean(statistics.median(x['ce_seconds'])*1000 for x in r['rows']),
            q_mean=statistics.mean(q),q_median=quantile(q,.5),q_p95=quantile(q,.95),q_p99=quantile(q,.99),
            partition_build_seconds=statistics.median(sum(b.get(k,0) for k in ('domain_statistics','profiles','partition_fit')) for b in builds),
            cc_build_seconds=statistics.median(b['conditional_counts'] for b in builds),
            full_build_seconds=statistics.median(b['total'] for b in builds),state_mib=r['synopsis_bytes']/2**20,
            source=str(path.relative_to(output)),source_sha256=sha(path)))
    completed_rounds=0
    for dataset in protocol['datasets']:
        rounds=[]
        for seed in protocol['sampling_seeds']:
            p=output/'frequency'/dataset/str(seed)/'result.json'
            if p.exists() and read(p)['status']=='complete':rounds.append(read(p))
        completed_rounds+=len(rounds)
        if len(rounds)==10:
            for method in protocol['table6_methods']:
                keys=('build_seconds','state_mib','mean_ce_ms','q_mean','q_median','q_p95','q_p99')
                frequency.append(dict(dataset=dataset,method=method,seeds=10,
                    **{k:statistics.mean(r['metrics'][method][k] for r in rounds) for k in keys}))
    save(output/'summary.json',dict(table4_5=partitions,table6=frequency,
        partition_configurations_complete=len(partitions),partition_configurations_expected=44,
        frequency_seed_rounds_complete=completed_rounds,frequency_seed_rounds_expected=40,
        tables_2_3_source='Authoritative current server_runs/full results; original and replacement attempts retained'))
    (output/'report.md').write_text('# Tables 4–6 follow-up\n\nPartition configurations: %d/44. Frequency seed rounds: %d/40.\n\n'
        'Raw per-query timings, build stages, state hashes, and NumPy/SQL validations are retained; summary.json contains the table statistics.\n'
        %(len(partitions),completed_rounds))


def predecessor_finished(state, output, expected_jobs):
    if state.get('phase')!='full' or state['status'] not in ('complete','failed'):
        return False
    terminal=('complete','complete_with_query_failures','failed')
    return all((output/job['id']/'status.json').is_file() and
               read(output/job['id']/'status.json')['status'] in terminal for job in expected_jobs)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ROOT/'server_runs/paper_tables_4_6')
    p.add_argument('--preflight',action='store_true')
    p.add_argument('--worker',choices=['partition','frequency'])
    p.add_argument('--dataset');p.add_argument('--strategy');p.add_argument('--seed',type=int)
    p.add_argument('--predecessor-status',type=Path,default=Path.home()/'ce-control/status.json')
    p.add_argument('--status',type=Path,default=Path.home()/'ce-control/paper-followup-status.json')
    args=p.parse_args();protocol,baseline=preflight()
    if args.preflight:
        print('Preflight passed: frozen sources, four datasets, 44 partition configurations, 40 three-method seed rounds. No measurements executed.')
        return 0
    environment()
    if args.worker:
        return partition_worker(args,protocol,baseline) if args.worker=='partition' else frequency_worker(args,protocol,baseline)
    def status(state,**details):
        save(args.status,dict(status=state,updated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            exclusive_machine=True,tables_2_3='Reuse current campaign',**details))
    status('queued',waiting_for=str(args.predecessor_status))
    while True:
        predecessor=read(args.predecessor_status)
        if predecessor_finished(predecessor,ROOT/'server_runs/full',baseline['jobs']):break
        if predecessor['status']=='failed':
            status('predecessor_failed',reason='Current campaign failed; follow-up did not start')
            return 1
        time.sleep(30)
    lock=ROOT/'full_scale_benchmark/results/benchmark_machine.lock'
    with lock.open('a') as held:
        fcntl.flock(held,fcntl.LOCK_EX)
        assert predecessor_finished(read(args.predecessor_status),ROOT/'server_runs/full',baseline['jobs'])
        args.output.mkdir(parents=True,exist_ok=True)
        save(args.output/'protocol.json',protocol)
        # Covers a final baseline that failed before reaching its measurement
        # callback; ordinary dataset boundaries execute these controls earlier.
        status('running',stage='complete_any_pending_dataset_end_cc_controls')
        sys.path.insert(0,str(ROOT/'full_scale_benchmark/server_native_duckdb'))
        from pending_repairs import run as run_repairs
        run_repairs(baseline,ROOT/'server_runs/full')
        # The long-lived scheduler remembers earlier failures even after a
        # stage-boundary repair succeeds. Preserve that exit record explicitly.
        predecessor=read(args.predecessor_status)
        if predecessor['status']=='failed' and all(read(ROOT/'server_runs/full'/j['id']/'status.json')['status']
                in ('complete','complete_with_query_failures') for j in baseline['jobs']):
            save(args.output/'predecessor_before_repairs.json',predecessor)
            predecessor.update(status='complete',exit_code=0,
                reconciliation='All job statuses verified after queued repairs',
                original_scheduler_exit_code=predecessor.get('exit_code'))
            save(args.predecessor_status,predecessor)
        from dataset_end_cc import run_pending
        run_pending(baseline,ROOT/'server_runs/full')
        status('running',stage='export_tables2_3_from_current_results')
        subprocess.run([sys.executable,str(HERE/'recompute_tables.py'),'--run-dir',str(ROOT/'server_runs/full'),
                        '--output',str(args.output/'tables2_3_and_execution_statistics.json')],check=True)
        for dataset in protocol['datasets']:
            for strategy in protocol['strategies']:
                status('running',stage='tables4_5',dataset=dataset,strategy=strategy)
                command=[sys.executable,str(Path(__file__)),'--worker','partition','--dataset',dataset,
                    '--strategy',strategy,'--output',str(args.output)]
                with (args.output/(dataset+'__'+strategy+'.log')).open('a') as log:
                    result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=43200)
                if result.returncode:
                    status('failed',stage='tables4_5',dataset=dataset,strategy=strategy,exit_code=result.returncode)
                    return 1
                report(args.output,protocol)
        for dataset in protocol['datasets']:
            for seed in protocol['sampling_seeds']:
                status('running',stage='table6',dataset=dataset,seed=seed)
                command=[sys.executable,str(Path(__file__)),'--worker','frequency','--dataset',dataset,
                    '--seed',str(seed),'--output',str(args.output)]
                with (args.output/(dataset+'__seed'+str(seed)+'.log')).open('a') as log:
                    result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=43200)
                if result.returncode:
                    status('failed',stage='table6',dataset=dataset,seed=seed,exit_code=result.returncode)
                    return 1
                report(args.output,protocol)
        status('complete',output=str(args.output))
    return 0


if __name__=='__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        import traceback
        traceback.print_exc()
        if '--worker' not in sys.argv and '--preflight' not in sys.argv:
            path=Path.home()/'ce-control/paper-followup-status.json'
            if '--status' in sys.argv:
                path=Path(sys.argv[sys.argv.index('--status')+1])
            save(path,dict(status='failed',error=repr(error),
                updated_utc=datetime.datetime.now(datetime.timezone.utc).isoformat()))
        raise SystemExit(1)
