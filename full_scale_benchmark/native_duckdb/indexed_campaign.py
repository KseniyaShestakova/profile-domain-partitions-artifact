"""Queue PK, then PK+FK experiments after the existing native campaign and retry."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT/'full_scale_benchmark'
sys.path[:0] = [str(HERE), str(HERE/'reproduction')]
from native_duckdb.run_matrix import METHODS, save, sha, report
from native_duckdb.local_servers import server
from native_duckdb.indexed_executor import definitions


def methods(dataset):
    return METHODS + (['factorjoin_stats100'] if dataset == 'stats' else
                      ['deepdb_python', 'factorjoin_job_sampling'] if dataset == 'imdb_full' else [])


def quantile(values, p):
    values = sorted(values)
    if not values:
        return None
    at = (len(values)-1)*p
    lo = math.floor(at); hi = math.ceil(at)
    return values[lo] + (values[hi]-values[lo])*(at-lo)


def successful(data):
    repeats = data['configuration']['execution_repeats']
    return {r['index']: r for r in data['rows'] if len(r.get('end_to_end', [])) == repeats
            and all(e['status'] == 'ok' and e.get('truth_verified') for e in r['end_to_end'])}


def value(row, key='total_seconds'):
    return statistics.median(e[key] for e in row['end_to_end'])


def comparisons(a, b):
    # a/b: speed-up of b over a; query SQL and truth must agree.
    pairs = []
    for i in sorted(a.keys() & b.keys()):
        if (a[i]['sql'], a[i]['truth']) != (b[i]['sql'], b[i]['truth']):
            raise AssertionError(('Mismatched workload instance', i))
        pairs.append(dict(index=i, numerator_seconds=value(a[i]), denominator_seconds=value(b[i]),
                          speedup=value(a[i])/value(b[i])))
    ratios = [p['speedup'] for p in pairs]
    return dict(matched_queries=len(pairs), median=quantile(ratios, .5), p95=quantile(ratios, .95),
                geometric_mean=math.exp(statistics.mean(map(math.log, ratios))) if ratios else None,
                total_time_ratio=sum(p['numerator_seconds'] for p in pairs)/sum(p['denominator_seconds'] for p in pairs) if pairs else None,
                pairs=pairs)


def combined_report(output, baseline):
    manifests = [('none', json.loads((baseline/'campaign.json').read_text()))]
    for mode in ('pk', 'pk_fk'):
        p = output/mode/'campaign.json'
        if p.exists():
            manifests.append((mode, json.loads(p.read_text())))
    records = {}
    for mode, manifest in manifests:
        for job in manifest['jobs']:
            p = Path(job['result'])
            if p.exists():
                d = json.loads(p.read_text())
                records[(mode, job['dataset'], job['method'])] = (d, successful(d), p)
    rows = []
    for (mode, dataset, method), (d, good, path) in records.items():
        times = [value(r)*1000 for r in good.values()]
        row = dict(index_mode=mode, dataset=dataset, method=method, status=d['status'],
                   successful_queries=len(good), total_queries=d['total_query_count'],
                   e2e_mean_ms=statistics.mean(times) if times else None,
                   e2e_median_ms=quantile(times, .5), e2e_p95_ms=quantile(times, .95),
                   result=str(path), result_sha256=sha(path))
        for key, label in [('planning_and_estimation_seconds', 'planning_mean_ms'),
                           ('execution_seconds', 'execution_mean_ms')]:
            row[label] = statistics.mean(value(r, key)*1000 for r in good.values()) if good else None
        for label, reference in [('cc', (mode, dataset, 'conditional')),
                                 ('no_index', ('none', dataset, method))]:
            if reference in records:
                # Method/CC >1 means CC is faster; no-index/indexed >1 means indexed is faster.
                row[label+'_comparison'] = comparisons(good, records[reference][1]) if label == 'cc' else comparisons(records[reference][1], good)
        plans = [e['physical_plan'] for r in good.values() for e in r['end_to_end']]
        def scans(nodes):
            return sum((1 if 'INDEX' in str(n.get('extra_info', {}).get('Type', '')).upper() else 0)
                       + scans(n.get('children', [])) for n in nodes)
        row['planned_index_scans'] = sum(scans(plan) for plan in plans)
        rows.append(row)
    audit = baseline/'validation.json'
    validation = json.loads(audit.read_text()) if audit.exists() else None
    doc = dict(status=json.loads((output/'queue.json').read_text())['status'], rows=rows,
               no_index_validation=validation,
               protocol='Median of 3 online E2E repetitions per query; then workload mean/median/p95. Failed queries excluded with coverage explicit. All speedups pair identical successful SQL/truth instances.',
               index_timing='Bulk loading, index building, catalog/key checks and model loading excluded; fresh CE/bridge, native prepare and execution included.',
               cc_ratio='method / CC: >1 means CC faster',
               no_index_ratio='no-index / indexed same method: >1 means indexed faster',
               scan_note='EXPLAIN scan choices are planning evidence, not runtime counts of dynamic index use.')
    if (output/'recovery.json').exists():
        doc['recovery']=json.loads((output/'recovery.json').read_text())
        if doc['recovery']['status']!='finished' and doc['status']=='finished':
            doc['status']='recovery_pending'
    save(output/'comparison.json', doc)
    columns=['index_mode','dataset','method','status','successful_queries','total_queries','e2e_mean_ms',
             'e2e_median_ms','e2e_p95_ms','planning_mean_ms','execution_mean_ms','planned_index_scans']
    with (output/'comparison.csv').open('w', newline='') as stream:
        writer=csv.DictWriter(stream, fieldnames=columns+['cc_speedup_median','cc_speedup_p95','no_index_speedup_median','no_index_speedup_p95'])
        writer.writeheader()
        for r in rows:
            flat={k:r[k] for k in columns}
            for label in ('cc','no_index'):
                for q in ('median','p95'):
                    flat[label+'_speedup_'+q]=r.get(label+'_comparison',{}).get(q)
            writer.writerow(flat)
    lines=['# DuckDB native injection: no indexes / PK / PK+FK', '', doc['protocol'], '', doc['index_timing'], '',
           'CC speed-up = method/CC (>1 means CC faster). Index speed-up = no-index/indexed (>1 means indexed faster).', '',
           'JOB-light uses the existing six-table projection: title.id is the only retained PK; five movie_id columns are FK indexes. No synthetic IDs or extra columns.', '',
           'The preserved no-index audit flags STATS PRICE standalone-prediction drift from historical results. This remains visible in comparison.json; these measurements are not a passed historical-parity reproduction.', '',
           '| Indexes | Dataset | Method | Coverage | Mean ms | Median ms | p95 ms | CC median speed-up | CC p95 speed-up |',
           '|---|---|---|---|---:|---:|---:|---:|---:|']
    def fmt(x): return '—' if x is None else f'{x:.3f}'
    for r in rows:
        c=r.get('cc_comparison', {})
        lines.append(f"| {r['index_mode']} | {r['dataset']} | {r['method']} | {r['successful_queries']}/{r['total_queries']} | {fmt(r['e2e_mean_ms'])} | {fmt(r['e2e_median_ms'])} | {fmt(r['e2e_p95_ms'])} | {fmt(c.get('median'))} | {fmt(c.get('p95'))} |")
    (output/'comparison.md').write_text('\n'.join(lines)+'\n')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--after-campaign',type=Path,required=True)
    p.add_argument('--after-retry',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    baseline=a.after_campaign.resolve();retry=a.after_retry.resolve();output=a.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    library=HERE/'native_duckdb/build/libduckdb.dylib'
    plan=dict(status='queued',created_utc=datetime.now(timezone.utc).isoformat(),
              after_campaign=str(baseline),after_retry=str(retry),library_sha256=sha(library),
              order=['pk','pk_fk'],execution_repeats=3,query_timeout_seconds=60,
              methods={ds:methods(ds) for ds in ('stats','financial','imdb_full')},
              index_definitions={mode:{ds:definitions(ds,mode) for ds in ('stats','financial','imdb_full')} for mode in ('pk','pk_fk')},
              jobs_per_treatment=45,completed_treatments=[])
    save(output/'queue.json',plan)
    wake=subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())])
    try:
        while True:
            try:
                master=json.loads((baseline/'campaign.json').read_text())
                final=json.loads((baseline/'finalization.json').read_text())
                retry_doc=json.loads(retry.read_text())
                if master['status']=='complete_with_explicit_coverage' and retry_doc['status']=='finished':
                    break
                if master['status'] in ('stopped_by_user','paused') or retry_doc['status']=='stopped_by_user':
                    plan['status']='blocked_by_stopped_dependency';save(output/'queue.json',plan);return
            except (FileNotFoundError,json.JSONDecodeError):
                pass
            time.sleep(5)
        plan.update(status='running',started_utc=datetime.now(timezone.utc).isoformat(),
                    predecessor_finalization=final,baseline_campaign_sha256=sha(baseline/'campaign.json'),
                    retry_result_sha256=sha(retry),
                    baseline_result_hashes={j['result']:sha(j['result']) for j in master['jobs']})
        save(output/'queue.json',plan)
        combined_report(output,baseline)
        baseline_jobs={(j['dataset'],j['method']):j for j in master['jobs']}
        env=dict(os.environ,PYTHONHASHSEED='0',PYTHONPYCACHEPREFIX='/tmp/cardest-pycache',CARDEST_NATIVE_DUCKDB_LIBRARY=str(library))
        for mode in ('pk','pk_fk'):
            cohort=output/mode;cohort.mkdir()
            manifest=dict(status='running',protocol='native_duckdb_injection',index_mode=mode,
                          library=str(library),library_sha256=sha(library),execution_repeats=3,jobs=[])
            def checkpoint():
                save(cohort/'campaign.json',manifest);report(cohort);combined_report(output,baseline)
            checkpoint()
            for dataset in ('stats','financial','imdb_full'):
                for method in methods(dataset):
                    previous=baseline_jobs[(dataset,method)]
                    command=[sys.executable,str(HERE/'native_duckdb/indexed_worker.py'),'--dataset',dataset,'--method',method,
                             '--index-mode',mode,'--library',str(library),'--output',str(cohort)]
                    job=dict(dataset=dataset,method=method,status='running',command=command,
                             result=str(cohort/dataset/method/'result.json'),historical_reference=previous.get('historical_reference'),
                             no_index_result=previous['result'],no_index_result_sha256=sha(previous['result']))
                    manifest['jobs'].append(job);checkpoint();tick=time.perf_counter()
                    with (cohort/f'{dataset}_{method}.log').open('w') as log:
                        try:
                            with server(method,cohort/f'{dataset}_{method}_server.log'):
                                child=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
                        except Exception:
                            traceback.print_exc(file=log);child=subprocess.CompletedProcess(command,1)
                    job.update(status='complete' if child.returncode==0 else 'failed_or_partial',
                               exit_code=child.returncode,wall_seconds=time.perf_counter()-tick)
                    checkpoint();print(mode,dataset,method,job['status'],flush=True)
            manifest['status']='complete_with_explicit_coverage';checkpoint()
            with (cohort/'audit.log').open('w') as log:
                audit=subprocess.run([sys.executable,str(HERE/'native_duckdb/audit_matrix.py'),'--input',str(cohort)],
                                     cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            save(cohort/'finalization.json',dict(status='passed' if audit.returncode==0 else 'needs_attention',
                                               completed_utc=datetime.now(timezone.utc).isoformat()))
            plan['completed_treatments'].append(mode);save(output/'queue.json',plan)
        changed=[path for path,digest in plan['baseline_result_hashes'].items() if sha(path)!=digest]
        if changed or sha(retry)!=plan['retry_result_sha256']:
            raise AssertionError(('Predecessor results changed',changed))
        plan['baseline_results_preserved']=True
        plan.update(status='finished',completed_utc=datetime.now(timezone.utc).isoformat())
        save(output/'queue.json',plan);combined_report(output,baseline)
    except BaseException:
        plan.update(status='interrupted_or_failed',error=traceback.format_exc());save(output/'queue.json',plan)
        raise
    finally:
        wake.terminate();wake.wait()


if __name__=='__main__':main()
