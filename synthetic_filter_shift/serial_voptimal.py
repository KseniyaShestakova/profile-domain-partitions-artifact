"""Serial V-optimal(F,F) + Block/CC on the frozen synthetic workload.

Construction and inference use the existing native implementation unchanged.
Run --run under the common machine lock, then aggregate with --report.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import costs
import baselines
from run import generate,workload,counts,exact_block
from common import full,query_text,qerror
from adapters.local import Ours
from build_paths import native_library,executable
from conditional_reference import read_packed,verify_summaries,HybridReference
from full_statistics import describe
import numpy as np
import duckdb

VARIANTS=['serial_voptimal_block','serial_voptimal_cc']
LABELS=dict(serial_voptimal_block='Serial V-optimal + Block',serial_voptimal_cc='Serial V-optimal + CC')


def run(args):
    output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    reference_path=Path(args.reference).resolve();reference=json.loads(reference_path.read_text())
    queries=[q for _,q in workload()]
    for i,case in enumerate(reference['runs']):
        base=output/f'case{i:02d}_seed{case["seed"]}_dependence{case["strength"]:g}'
        tables=generate(case['seed'],case['strength'],reference['configuration']['keys'])
        for table,frame in tables.items():
            assert hashlib.sha256(frame.to_numpy(dtype='<i8').tobytes()).hexdigest()==case['table_sha256'][table]
        domains={'key':[(t,'k') for t in tables]}
        spectral=reference_path.parent/f'seed{case["seed"]}_dependence{case["strength"]:g}'
        saved_metrics=json.loads((spectral/'spectral_cc/metrics.json').read_text())
        budget=saved_metrics['synopsis_budget_bytes']
        assert baselines.digest(native_library())==saved_metrics['native_library_sha256']
        for query,row in zip(queries,case['rows']):
            assert query_text(costs.compile_sql(row['sql']))==query_text(query)
        full_maps=None
        for variant in VARIANTS:
            directory=base/variant;path=directory/'result.json'
            if path.exists():
                old=json.loads(path.read_text());assert old['status']=='complete'
                assert old['driver_sha256']==baselines.digest(__file__)
                if variant.endswith('_block'):full_maps,_=full.read_synopsis(directory/'synopsis.bin')
                print('REUSED',i,variant,flush=True);continue
            directory.mkdir(parents=True,exist_ok=False)
            sampling='block' if variant.endswith('_block') else 'conditional_budget'
            config=dict(seed=case['seed'],partition_strategy='serial_voptimal',sampling_strategy=sampling,
                rows_per_table=8192,preprocess_repeats=1,synopsis_budget_bytes=budget)
            record=dict(case=i,method=variant,seed=case['seed'],strength=case['strength'],status='building',rows=[],
                reference_sha256=baselines.digest(reference_path),driver_sha256=baselines.digest(__file__),
                configuration=config,block_cap=64,repeats=3,
                timing_scope='Same warm common SQL frontend and IR/backend scopes as costs.py; per-query median of 3 calls',
                budget_scope='CC uses the identical byte cap as frozen Spectral CC. Block uses 8192 rows/table. No training predicates.',
                historical_implementation_sha256=baselines.digest(HERE.parent/'cpp/src/preprocessing/historical_partition.cpp'))
            baselines.save(path,record)
            print('BUILD',i,variant,flush=True)
            model=Ours(tables,domains,{},directory,config)
            try:
                if sampling=='block':
                    full_maps,sample=full.read_synopsis(directory/'synopsis.bin')
                    assert len(full_maps['key'][2])==64
                    maps=full_maps;summaries={};state=directory/'synopsis.txt'
                    files=[state]
                    record['full_assignment_sha256']=hashlib.sha256(full_maps['key'][1].tobytes()).hexdigest()
                else:
                    assert full_maps is not None
                    state=directory/'synopsis.bin';files=[state,Path(str(state)+'.counts')]
                    maps,sample=read_packed(state)
                    keys,labels,sizes=maps['key'];full_keys,full_labels,full_sizes=full_maps['key']
                    positions=np.searchsorted(full_keys,keys)
                    np.testing.assert_array_equal(keys,full_keys[positions])
                    np.testing.assert_array_equal(labels,full_labels[positions])
                    np.testing.assert_array_equal(sizes,full_sizes)
                    with duckdb.connect() as db:
                        db.execute('SET threads=1')
                        for table,frame in tables.items():db.register(table,frame)
                        summaries,evidence=verify_summaries(db,Path(str(state)+'.counts'),full_maps)
                    record['independent_summary_sql_validation']=evidence
                    assert sum(p.stat().st_size for p in files)<=budget
                independent=HybridReference(maps,sample,summaries,domains)
                record.update(status='running',partition=dict(blocks=len(full_maps['key'][2]),
                    key_count=len(full_maps['key'][0]),block_sizes=full_maps['key'][2].tolist()))
                for query,old in zip(queries,case['rows']):
                    row=dict(query=old['query'],sql=old['sql'],family=old['family'],truth=old['truth'],
                        budget_ms=None,error=None,observations=[])
                    model.estimate(costs.compile_sql(old['sql']))
                    for _ in range(3):
                        start=time.perf_counter_ns();compiled=costs.compile_sql(old['sql']);parsed=time.perf_counter_ns()
                        value=float(model.estimate(compiled));finished=time.perf_counter_ns()
                        assert math.isfinite(value) and value>=0
                        row['observations'].append(dict(estimate=value,qerror=qerror(value,old['truth']),
                            frontend_seconds=(parsed-start)/1e9,ir_to_estimate_seconds=(finished-parsed)/1e9,
                            sql_to_estimate_seconds=(finished-start)/1e9))
                    expected,covered=independent.estimate(query)
                    for observation in row['observations']:
                        np.testing.assert_allclose(observation['estimate'],expected,rtol=1e-9,atol=1e-6)
                    factors=[counts(tables[t],predicates,reference['configuration']['keys']) for t,_,_,predicates in query[0]]
                    full_count=exact_block(factors,full_maps['key'])
                    row.update(independent_estimate=expected,full_count_estimate=full_count,summary_atoms=covered)
                    if sampling!='block':
                        coverage=model.summary_coverage(query);row['coverage']=coverage
                        assert coverage['summary_atoms']==covered
                        if covered==len(query[0]):np.testing.assert_allclose(expected,full_count,rtol=1e-9,atol=1e-6)
                    record['rows'].append(row);baselines.save(path,record)
                record.update(status='complete',metrics=model.metrics)
                record['metrics'].update(serialized_state_bytes=sum(p.stat().st_size for p in files),
                    state_size_kind='Actual opened Block text synopsis or packed CC plus exact-count sidecar',
                    state_files={str(p):dict(bytes=p.stat().st_size,sha256=baselines.digest(p)) for p in files})
                baselines.save(path,record);print('COMPLETE',i,variant,flush=True)
            finally:model.close()


def report(args):
    output=Path(args.output).resolve();reference_path=Path(args.reference).resolve()
    reference=json.loads(reference_path.read_text())
    previous=json.loads(Path(args.previous).read_text())
    assert previous['reference_sha256']==baselines.digest(reference_path)
    records=[];manifest={};seen=set();parity=0;summary_tables=0
    for path in sorted(output.glob('case*/*/result.json')):
        r=json.loads(path.read_text());assert r['status']=='complete'
        assert r['driver_sha256']==baselines.digest(__file__)
        assert r['reference_sha256']==baselines.digest(reference_path)
        assert (r['case'],r['method']) not in seen;seen.add((r['case'],r['method']))
        assert len(r['rows'])==48 and len({q['query'] for q in r['rows']})==48
        for row in r['rows']:
            old=reference['runs'][r['case']]['rows'][row['query']]
            assert (row['sql'],row['truth'],row['family'])==(old['sql'],old['truth'],old['family'])
            assert len(row['observations'])==3
            for o in row['observations']:
                assert math.isclose(o['qerror'],qerror(o['estimate'],row['truth']),rel_tol=1e-12)
                assert o['frontend_seconds']>0 and o['ir_to_estimate_seconds']>0
                assert math.isclose(o['frontend_seconds']+o['ir_to_estimate_seconds'],o['sql_to_estimate_seconds'],abs_tol=1e-12)
                np.testing.assert_allclose(o['estimate'],row['independent_estimate'],rtol=1e-9,atol=1e-6);parity+=1
            if r['method'].endswith('_cc') and row['summary_atoms']==len(workload()[row['query']][1][0]):
                np.testing.assert_allclose(row['independent_estimate'],row['full_count_estimate'],rtol=1e-9,atol=1e-6)
        for name,meta in r['metrics']['state_files'].items():
            assert Path(name).stat().st_size==meta['bytes'] and baselines.digest(name)==meta['sha256']
        if r['method'].endswith('_cc'):
            assert r['metrics']['serialized_state_bytes']<=r['configuration']['synopsis_budget_bytes']
            summary_tables+=len(r['independent_summary_sql_validation'])
        records.append(r);manifest[str(path)]=baselines.digest(path)
    assert len(seen)==24 and parity==3456
    def selected(cohort,case,row):
        if cohort=='All queries':return True
        if cohort=='All positive-result queries':return row['truth']>0
        if cohort=='Strong shifts (0.95)':return case['strength']==.95
        if cohort=='Common successful subset':return row['family']!='range'
        if cohort.startswith('Dependence '):return case['strength']==float(cohort.split()[-1])
        if cohort.startswith('Family '):return row['family']==cohort.split()[-1]
        raise ValueError(cohort)
    cohorts=list(dict.fromkeys(r['cohort'] for r in previous['rows']))
    added=[]
    for cohort in cohorts:
        for method in VARIANTS:
            rows=[row for r in records if r['method']==method for row in r['rows']
                if selected(cohort,reference['runs'][r['case']],row)]
            item=dict(cohort=cohort,method=method,label=LABELS[method],budget_ms=None,policy='single_call',
                total_queries=len(rows),successful_queries=len(rows),failures=0,
                zero_truth_queries=sum(row['truth']==0 for row in rows),qerror_observations=3*len(rows),
                positive_join_zero_predictions=sum(row['truth']>0 and o['estimate']==0 for row in rows for o in row['observations']))
            for prefix,values in [('latency_sql_ms',[float(np.median([o['sql_to_estimate_seconds'] for o in row['observations']]))*1000 for row in rows]),
                ('latency_ir_ms',[float(np.median([o['ir_to_estimate_seconds'] for o in row['observations']]))*1000 for row in rows]),
                ('qerror',[o['qerror'] for row in rows for o in row['observations']])]:
                item.update({prefix+'_'+k:v for k,v in describe(values).items()})
            prior=next(r for r in previous['rows'] if r['cohort']==cohort)
            assert item['total_queries']==prior['total_queries']
            added.append(item)
    order=['frequency_block','serial_voptimal_block','serial_voptimal_cc',*costs.METHODS]
    combined=previous['rows']+added
    combined.sort(key=lambda r:(cohorts.index(r['cohort']),order.index(r['method']),r['budget_ms'] or 0,r['policy']))
    result=dict(definitions=previous['definitions'],rows=combined,original_statistics=str(Path(args.previous).resolve()),
        original_statistics_sha256=baselines.digest(args.previous),serial_source_hashes=manifest,
        reference_sha256=baselines.digest(reference_path),generator_sha256=baselines.digest(__file__))
    baselines.save(output/'combined_statistics.json',result)
    with (output/'combined_statistics.csv').open('w') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(combined[0]));writer.writeheader();writer.writerows(combined)
    def table(cohort,scope='latency_sql_ms'):
        lines=['| Method / policy | Coverage | Lat. mean | Lat. median | Lat. p95 | Lat. p99 | Q mean | Q median | Q p95 | Q p99 |',
               '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for row in combined:
            if row['cohort']!=cohort:continue
            vals=[row[prefix+'_'+k] for prefix in (scope,'qerror') for k in ('mean','median','p95','p99')]
            lines.append('| '+row['label']+f' | {row["successful_queries"]}/{row["total_queries"]} | '+' | '.join(f'{v:,.4g}' for v in vals)+' |')
        lines.append('| FLAT | Unavailable | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |')
        return '\n'.join(lines)
    lines=['# Synthetic comparison including Serial V-optimal','',
        'All prior measured values are copied unchanged from the validated full statistics report. '
        'The added Serial V-optimal(F,F) partitioner is the existing native implementation, with a 64-block cap. '
        'Block uses 8,192 sampled rows/table and the original three seeds. CC uses the exact same per-case serialized byte cap as Spectral CC. '
        'Neither variant uses training predicates or target answer labels.','',
        'Latency is milliseconds, including the common SQL frontend and adapter/backend inference. '
        'For each query, latency is the median of three warm calls; table statistics then aggregate across queries. '
        'Single-call q-error pools three observations/query. WJ ×3 uses the median prediction and summed latency. '
        'Means are arithmetic and quantiles use NumPy linear interpolation. Empty answers use max(cardinality,1) clamping. '
        'The full workload contains 48 empty joins. Partial baseline coverage is explicit; FLAT remains unavailable.','']
    for cohort in ['All queries','Strong shifts (0.95)','All positive-result queries','Common successful subset']:
        lines += ['## '+cohort,'',table(cohort),'']
    lines+=['## IR-to-estimate latency (ms), full workload','',
        'This scope excludes only the common SQL frontend; adapter serialization/backend parsing and inference remain included.','',
        table('All queries','latency_ir_ms'),'','## Validation','',
        f'24 new model jobs cover both variants on all 576 queries each. All {parity:,} timed predictions match an independent '
        f'NumPy factor-contraction reference. Exact conditional-count summaries were checked with SQL for {summary_tables} table states. '
        'Covered CC predictions also match full-data block contraction, fitted Block/CC partitions agree, and every CC state is within '
        'the Spectral CC byte cap. Original data hashes and all target SQL/truth identities are preserved. '
        'CSV/JSON also include every dependence level and filter family. Prior statistics and their sources are unchanged.']
    (output/'report.md').write_text('\n'.join(lines)+'\n')
    (output/'combined_table.md').write_text(table('All queries')+'\n')
    validation=dict(status='passed',new_models=24,queries_per_variant=576,timed_observations=parity,
        independent_numpy_checks=parity,sql_summary_table_checks=summary_tables,matched_cc_budgets=12,
        unchanged_prior_statistic_rows=len(previous['rows']))
    baselines.save(output/'validation.json',validation)
    print(json.dumps(validation));print(output/'report.md')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference',default=str(HERE/'results_20261124/results.json'))
    parser.add_argument('--previous',default=str(HERE/'full_statistics_20261126/statistics.json'))
    parser.add_argument('--output',default=str(HERE/'serial_voptimal_20261126'))
    parser.add_argument('--run',action='store_true');parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    if args.run:run(args)
    if args.report:report(args)
