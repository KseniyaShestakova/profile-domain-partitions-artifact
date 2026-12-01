"""Fresh same-estimator literature partition comparison; one worker per dataset.

Run through reproduction/benchmark_exclusive.py, with CARDEST_BUILD_DIR pointing
at the isolated build. No published system's original estimates are compared:
every partition feeds the same budgeted conditional-count backend with block-stratified fallback sampling.
"""
import argparse
import ctypes as C
import csv
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / 'deps_legacy'))
from common import ROOT, DATASETS, QUERY_COUNTS, full, qerror, query_text, sql
from build_paths import executable, native_library
import native_api as native
import numpy as np
import duckdb
sys.path.insert(0, str(HERE / "reproduction"))
from conditional_reference import read_packed, verify_summaries, HybridReference
from validate_conditional_counts import read_counts

STRATEGIES = ['degree_preserved', 'spectral', 'frequency', 'serial_voptimal',
              'end_biased', 'compressed', 'maxdiff', 'factorjoin_greedy',
              'characteristic_sets', 'sumrdf_typed', 'mhist_profile', 'stholes_profile']
NAMES = dict(zip(STRATEGIES, ['Ours: degree-preserving spectral', 'Ours: plain spectral',
    'Ours: frequency + heavy keys', 'Serial V-optimal (F,F)', 'End-biased (F,F)',
    'Compressed (F,F)', 'MaxDiff (F,F)', 'FactorJoin GBSA transfer',
    'Characteristic role sets (adaptation)', 'SumRDF typed degrees (adaptation)',
    'MHIST-2 profile space (adaptation)', 'STHoles profile windows (adaptation)']))


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2, allow_nan=False)+'\n')
    temporary.replace(path)


def percentiles(values):
    return dict(mean=float(np.mean(values)), median=float(np.median(values)),
                p95=float(np.quantile(values, .95))) if values else dict(mean=None, median=None, p95=None)


def sample_hash(sample):
    digest = hashlib.sha256()
    for table, columns in sorted(sample.items()):
        digest.update(table.encode())
        for column, array in sorted(columns.items()):
            digest.update(column.encode())
            digest.update(np.ascontiguousarray(array, dtype='<f8').tobytes())
    return digest.hexdigest()


def block_samples(sample, maps, domains):
    sizes = {d: arrays[2].astype(float) for d, arrays in maps.items()}
    for domain, roles in domains.items():
        keys, labels, counts = maps[domain]
        assert np.array_equal(np.bincount(labels, minlength=len(counts)), counts)
        assert len(counts) <= 64 and (counts > 0).all()
        for table, column in roles:
            values = sample[table][column]
            valid = np.isfinite(values)
            blocks = np.full(len(values), -1, dtype=np.int64)
            positions = np.searchsorted(keys, values[valid])
            assert np.array_equal(keys[positions], values[valid])
            blocks[valid] = labels[positions]
            sample[table]['__b_'+column] = blocks
    return sizes


def worker(args):
    directory = Path(args.output).resolve() / args.dataset
    directory.mkdir(parents=True, exist_ok=True)
    print('LOAD', args.dataset, flush=True)
    tables, domains, queries, compiled, *_ = full.bench.study.load(args.dataset)
    assert len(compiled) == QUERY_COUNTS[args.dataset]
    source = directory / 'source.bin'
    if not source.exists():
        full.write_source(source, tables, domains, {})
    source_sha = sha(source)
    budget_source = Path(args.budget_source)
    budget = json.loads(budget_source.read_text())['datasets'][args.dataset]['budget_bytes']
    db = duckdb.connect()
    db.execute('SET threads=1')
    db.execute("SET memory_limit='4GB'")
    db.execute("SET temp_directory='"+str(directory/'validation_spill').replace("'","''")+"'")
    for table, frame in tables.items(): db.register(table, frame)
    workload_sha = hashlib.sha256(json.dumps([(sql(q), queries[i]['truth']) for i, q in enumerate(compiled)], sort_keys=True).encode()).hexdigest()
    environment = dict(platform=platform.platform(), python=sys.version, numpy=np.__version__,
        native_backend=native.backend_name(), build_directory=str(native_library().parent),
        native_library_sha256=sha(native_library()), preprocess_binary_sha256=sha(executable('cardest_preprocess_benchmark')),
        threads={k: os.environ.get(k) for k in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS')})
    sources = [ROOT/'cpp/CMakeLists.txt', *sorted((ROOT/'cpp/src').rglob('*.cpp')),
               *sorted((ROOT/'cpp/include').rglob('*.hpp')), ROOT/'cpp/tools/preprocess_benchmark.cpp',
               ROOT/'cpp/tools/native_bridge.cpp', Path(__file__), Path(__file__).parent/'CONDITIONAL_PARTITION_COMPARISON.md',
               HERE/'reproduction/conditional_reference.py', HERE/'reproduction/validate_conditional_counts.py']
    hashes = {str(p.relative_to(ROOT)): sha(p) for p in sources}
    baseline_hash = None
    failed = False
    # Rotate execution order across datasets, without overlapping measurements.
    offset = list(DATASETS).index(args.dataset) % len(args.strategies)
    order = args.strategies[offset:] + args.strategies[:offset]
    native.lib.ce_session_open.argtypes = [C.c_char_p,C.POINTER(C.c_void_p)]
    native.lib.ce_session_open.restype = C.c_int
    native.lib.ce_session_estimate.argtypes = [C.c_void_p,C.c_char_p,C.POINTER(C.c_double),C.POINTER(C.c_size_t)]
    native.lib.ce_session_estimate.restype = C.c_int
    native.lib.ce_session_close.argtypes = [C.c_void_p]
    for strategy in order:
        out = directory / strategy
        out.mkdir(exist_ok=True)
        path = out / 'result.json'
        if path.exists():
            previous = json.loads(path.read_text())
            if previous['status'] != 'complete':
                raise RuntimeError('Incomplete evidence exists; use a new output root: '+str(path))
            assert previous['source_sha256'] == source_sha and previous['workload_sha256'] == workload_sha
            assert previous['source_hashes'] == hashes, 'Implementation changed; use a fresh output root'
            assert previous['configuration'] == dict(block_cap=64, rows_per_table=args.rows, seed=args.seed,
                sampling='conditional_budget', synopsis_budget_bytes=budget, ce_repeats=args.repeats, build_repeats=args.build_repeats)
            assert previous['synopsis_bytes'] <= budget
            print('PRESERVED',args.dataset,strategy,flush=True)
            continue
        record = dict(dataset=args.dataset, strategy=strategy, name=NAMES[strategy], status='building', rows=[],
            source_sha256=source_sha, workload_sha256=workload_sha, environment=environment, source_hashes=hashes,
            configuration=dict(block_cap=64, rows_per_table=args.rows, seed=args.seed, sampling='conditional_budget', synopsis_budget_bytes=budget,
                               ce_repeats=args.repeats, build_repeats=args.build_repeats),
            source_rows={t:len(df) for t,df in tables.items()})
        save(path, record)
        handle = C.c_void_p()
        try:
            print('BUILD',args.dataset,strategy,flush=True)
            output = out / 'synopsis.bin'
            command = [str(executable('cardest_preprocess_benchmark')), str(source),str(output),
                       str(args.build_repeats),str(args.seed),strategy,'conditional_budget',str(args.rows),'--byte-budget='+str(budget)]
            record['build_command'] = command
            tick = time.perf_counter()
            child = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            (out/'build.stdout').write_text(child.stdout)
            (out/'build.stderr').write_text(child.stderr)
            if child.returncode:
                raise RuntimeError('Preprocessor failed: '+child.stderr[-4000:])
            record['build_process_wall_seconds'] = time.perf_counter()-tick
            builds = [json.loads(line) for line in child.stdout.splitlines()]
            record['native_builds'] = builds
            # Each build has separately measured statistics, profile, fit, and
            # sampling stages. Serialization and input-file reads are excluded.
            record['build_seconds'] = percentiles([r['total'] for r in builds])
            record['partition_fit_seconds'] = percentiles([r.get('partition_fit',0.) for r in builds])
            record['partition_build_seconds'] = percentiles([sum(r.get(s,0.) for s in ('domain_statistics','profiles','partition_fit')) for r in builds])
            maps, sample = read_packed(output)
            record['sample_sha256'] = sample_hash(sample)
            record['sample_audit_sha256'] = sha(str(output)+'.audit.tsv')
            record['samples'] = {t:len(a['__w']) for t,a in sample.items()}
            record['partitions'] = {d:dict(keys=int(a[2].sum()), retained_keys=len(a[0]), blocks=len(a[2]), block_sizes=a[2].tolist(),
                assignment_sha256=hashlib.sha256(a[0].tobytes()+a[1].tobytes()).hexdigest()) for d,a in maps.items()}
            packed = output
            record['synopsis_bytes'] = packed.stat().st_size + Path(str(packed)+'.counts').stat().st_size
            assert record['synopsis_bytes'] <= budget
            record['synopsis_sha256'] = sha(packed)
            record['synopsis_counts_sha256'] = sha(str(packed)+'.counts')
            record['budget_source'] = str(budget_source)
            record['budget_source_sha256'] = sha(budget_source)
            record['conditional_build_seconds'] = percentiles([r.get('conditional_counts',0.) for r in builds])
            record['conditional_summary_metadata'] = json.loads(Path(str(output)+'.summary.json').read_text())
            # Archived maps serve only as an independent deterministic fitting
            # check and SQL verification input. Native fitting/inference are fresh.
            reference_state = out/'partition_reference.bin'
            reference_command = [str(executable('cardest_preprocess_benchmark')), str(source), str(reference_state), '0', str(args.seed), strategy, 'block', str(args.rows)]
            with (out/'partition_reference.log').open('w') as reference_log:
                subprocess.run(reference_command, stdout=reference_log, stderr=subprocess.STDOUT, check=True)
            full_maps, _ = full.read_synopsis(reference_state)
            for domain,(keys,labels,sizes) in maps.items():
                original=full_maps[domain];positions=np.searchsorted(original[0],keys)
                np.testing.assert_array_equal(keys,original[0][positions])
                np.testing.assert_array_equal(labels,original[1][positions])
                np.testing.assert_array_equal(sizes,original[2])
            record['partition_reference'] = dict(path=str(reference_state),sha256=sha(reference_state),same_fitted_partition=True,origin='Fresh untimed full-map construction on this server; no historical binary replay')
            summaries,evidence = verify_summaries(db,Path(str(output)+'.counts'),full_maps)
            record['independent_summary_validation'] = evidence
            record['reference_totals'] = {table:int(summary['totals'].sum()) for table,summary in summaries.items()}
            reference = HybridReference(maps,sample,summaries,domains)
            native.call('ce_session_open', str(packed).encode(), C.byref(handle))
            native.lib.ce_session_summary_coverage.argtypes=[C.c_void_p,C.c_char_p,C.POINTER(C.c_size_t),C.POINTER(C.c_size_t)]
            native.lib.ce_session_summary_coverage.restype=C.c_int
            record['status'] = 'estimating'
            save(path,record)
            for i, query in enumerate(compiled):
                row = dict(index=i,truth=queries[i]['truth'],sql=sql(query))
                result = C.c_double();cache = C.c_size_t()
                try:
                    for _ in range(2):
                        native.call('ce_session_estimate',handle,query_text(query).encode(),C.byref(result),C.byref(cache))
                    times=[];values=[]
                    for _ in range(args.repeats):
                        tick = time.perf_counter_ns()
                        native.call('ce_session_estimate',handle,query_text(query).encode(),C.byref(result),C.byref(cache))
                        times.append((time.perf_counter_ns()-tick)*1e-9)
                        values.append(result.value)
                    estimate=result.value
                    if not math.isfinite(estimate) or estimate<0: raise ValueError('Invalid estimate')
                    expected = reference.estimate(query)
                    assert expected is not None
                    reference_value, reference_covered = expected
                    assert math.isclose(estimate, reference_value, rel_tol=1e-8, abs_tol=1e-6), (i,estimate,reference_value)
                    covered=C.c_size_t();atoms=C.c_size_t()
                    native.call('ce_session_summary_coverage',handle,query_text(query).encode(),C.byref(covered),C.byref(atoms))
                    assert covered.value==reference_covered
                    row['conditional_coverage']=dict(summary_atoms=covered.value,total_atoms=atoms.value)
                    row.update(estimate=estimate, qerror=qerror(estimate,row['truth']),
                               ce_seconds=times,ce_median_seconds=float(np.median(times)),
                               repeated_values=values,reference_estimate=reference_value,reference_verified=True,error=None)
                    record['runtime_encoded_cache_bytes']=cache.value
                except Exception:
                    row['error']=traceback.format_exc()
                record['rows'].append(row)
            good=[r for r in record['rows'] if r.get('error') is None]
            record['summary']=dict(total=len(compiled),succeeded=len(good),
                qerror=percentiles([r['qerror'] for r in good]),
                ce_ms=percentiles([1000*r['ce_median_seconds'] for r in good]),
                false_zeros=sum(r['truth']>0 and r['estimate']==0 for r in good))
            record['status']='complete' if len(good)==len(compiled) else 'partial_query_failures'
        except Exception:
            record.update(status='failed',error=traceback.format_exc())
        finally:
            if handle.value: native.lib.ce_session_close(handle)
            save(path,record)
        print('END',args.dataset,strategy,record['status'],record.get('summary',{}),flush=True)
        failed |= record['status'] != 'complete'
    db.close()
    return int(failed)


def report(root):
    records=[]
    for path in sorted(root.glob('*/*/result.json')):
        d=json.loads(path.read_text());d['result_path']=str(path.relative_to(root));records.append(d)
    save(root/'summary.json',records)
    columns=['dataset','strategy','coverage','mean_qerror','median_qerror','p95_qerror',
             'mean_ce_ms','median_ce_ms','p95_ce_ms','partition_build_s','partition_fit_s','synopsis_bytes','build_s','blocks','false_zeros','conditional_build_s','synopsis_budget_bytes','conditional_atoms','total_atoms','cc_atom_fraction']
    rows=[]
    for d in records:
        if 'summary' not in d: continue
        s=d['summary']
        rows.append(dict(dataset=d['dataset'],strategy=d['strategy'],coverage=f"{s['succeeded']}/{s['total']}",
            **{f'{k}_qerror':s['qerror'][k] for k in ('mean','median','p95')},
            **{f'{k}_ce_ms':s['ce_ms'][k] for k in ('mean','median','p95')},
            partition_build_s=d['partition_build_seconds']['median'],partition_fit_s=d['partition_fit_seconds']['median'],
            synopsis_bytes=d['synopsis_bytes'],build_s=d['build_seconds']['median'],
            blocks='/'.join(str(p['blocks']) for p in d['partitions'].values()),false_zeros=s['false_zeros'],
            conditional_build_s=d['conditional_build_seconds']['median'],synopsis_budget_bytes=d['configuration']['synopsis_budget_bytes'],
            conditional_atoms=sum(r.get('conditional_coverage',{}).get('summary_atoms',0) for r in d['rows']),
            total_atoms=sum(r.get('conditional_coverage',{}).get('total_atoms',0) for r in d['rows'])))
        rows[-1]['cc_atom_fraction']=rows[-1]['conditional_atoms']/max(rows[-1]['total_atoms'],1)
    with (root/'comparison.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,columns);writer.writeheader();writer.writerows(rows)
    lines=['# Partition strategies with conditional counts','',
        'Fresh, serial, same-host measurements with the existing budgeted conditional-count backend. Up to 64 blocks/domain; '
        '8,192 block-stratified fallback rows/table (small tables retained in full); seed 17. '
        'Every strategy uses the same historical per-dataset synopsis byte cap and data-only summary selection policy. '
        'Partitions may change fallback sample rows, summary sizes and supported-atom coverage. '
        'All deployed summaries are checked against full-source SQL groups, and all query estimates and conditional-count coverage are independently verified.','',
        'Q-error uses max(estimate,1) and max(truth,1); mean is arithmetic, P95 is NumPy linear-interpolation quantile. '
        'CE is the per-query median of timed calls after two warmups, then aggregated across queries; '
        'it includes IR serialization, native parsing, preparation and evaluation, and excludes synopsis loading. '
        'Partition build includes domain statistics + profiles + fitting; fit alone is also reported. '
        'Build stages exclude source loading, file I/O, serialization and process startup. '
        'Full synopsis build and conditional-count construction are also recorded. Synopsis size is the deployed native packed sample/partial-key maps plus its conditional-count sidecar; runtime caches are separately recorded.','',
        'See [conditional-count protocol](../../CONDITIONAL_PARTITION_COMPARISON.md), [strategy definitions](../../HISTORICAL_PARTITIONS.md), and comparison.csv for all metrics. '
        'One seed is a controlled comparison, not a sampling-robustness study. No test query predicates or answers are used to build partitions.','']
    for dataset in DATASETS:
        chosen=[r for r in rows if r['dataset']==dataset]
        if not chosen: continue
        chosen.sort(key=lambda r:STRATEGIES.index(r['strategy']))
        lines += ['## '+dataset,'',
            '| Strategy | Coverage | Mean q | Median q | P95 q | CE mean ms | CE median ms | CE P95 ms | Partition build s | Fit s | Synopsis MiB | Blocks |',
            '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for r in chosen:
            fields=[NAMES[r['strategy']],r['coverage'],*[f"{r[c]:.5g}" for c in columns[3:11]],
                    f"{r['synopsis_bytes']/2**20:.4f}",r['blocks']]
            lines.append('| '+' | '.join(fields)+' |')
        failed=[d for d in records if d['dataset']==dataset and d['status']!='complete']
        for d in failed: lines += ['',f"Failure: {d['strategy']} ({d['status']}); see {d['result_path']}."]
        lines += ['', '| Strategy | CC build s | Full synopsis build s | Cap MiB | CC atoms / all atoms | False zeros |', '|---|---:|---:|---:|---:|---:|']
        for r in chosen:
            lines.append('| '+ ' | '.join([NAMES[r['strategy']],f"{r['conditional_build_s']:.5g}",f"{r['build_s']:.5g}",f"{r['synopsis_budget_bytes']/2**20:.4f}",f"{r['conditional_atoms']}/{r['total_atoms']}",str(r['false_zeros'])])+' |')
        lines.append('')
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    complete=sum(d['status']=='complete' for d in records)
    print('REPORT',complete,'/',len(records),'complete; verified query estimates:',sum(d.get('summary',{}).get('succeeded',0) for d in records),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    parser.add_argument('--datasets',nargs='+',choices=DATASETS,default=list(DATASETS))
    parser.add_argument('--strategies',nargs='+',choices=STRATEGIES,default=STRATEGIES)
    parser.add_argument('--dataset',choices=DATASETS)
    parser.add_argument('--worker',action='store_true')
    parser.add_argument('--report-only',action='store_true')
    parser.add_argument('--rows',type=int,default=8192)
    parser.add_argument('--seed',type=int,default=17)
    parser.add_argument('--repeats',type=int,default=7)
    parser.add_argument('--build-repeats',type=int,default=0,help='additional native builds beyond the initial build')
    args=parser.parse_args()
    if args.worker: return worker(args)
    root=Path(args.output).resolve();root.mkdir(parents=True,exist_ok=True)
    if not args.report_only:
        failed = False
        for dataset in args.datasets:
            command=[sys.executable,str(Path(__file__).resolve()),'--output',str(root),'--worker','--dataset',dataset,
                     '--rows',str(args.rows),'--seed',str(args.seed),'--repeats',str(args.repeats),'--build-repeats',str(args.build_repeats),
                     '--strategies',*args.strategies]
            with (root/(dataset+'.log')).open('a') as log:
                child=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT)
            print('DATASET',dataset,'worker exit',child.returncode,flush=True)
            failed |= child.returncode != 0
            report(root)
        return int(failed)
    else: report(root)


if __name__=='__main__': raise SystemExit(main())
