"""Validate new paper-configuration runs and compare immutable prior cohorts."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import pickle
import re
import random
import statistics as st
import sys
import warnings

ROOT=Path(__file__).resolve().parents[2];HERE=ROOT/'full_scale_benchmark'
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(Path(__file__).parent/'deps_factorjoin'))
from report_factorjoin_progressive import quantile,gmean


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,value): path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def successful(row,repeats=3):
    runs=row.get('end_to_end',[])
    return len(runs)==repeats and all(r['status']=='ok' for r in runs)
def timing(row,field): return st.median(r[field] for r in row['end_to_end'])
def median(values): return st.median(values) if values else None


def metrics(record):
    valid=[r for r in record['rows'] if r.get('estimate') is not None and math.isfinite(r['estimate'])]
    repeats=record.get('protocol',{}).get('execution_repeats',record.get('configuration',{}).get('execution_repeats',3))
    completed=[r for r in valid if successful(r,repeats)]
    errors=[r['qerror'] for r in valid]
    out=dict(queries=len(record['rows']),ce_coverage=len(valid),e2e_coverage=len(completed),execution_repetitions=repeats,
        q50=quantile(errors,.5),q95=quantile(errors,.95),q99=quantile(errors,.99),
        ce_median_ms=median([1000*r['estimation_seconds'] for r in valid]),
        batch_median_ms=median([1000*r['all_subplan_estimation_seconds'] for r in valid if 'all_subplan_estimation_seconds' in r]),
        query_errors=[dict(index=r['index'],error=r.get('error')) for r in record['rows'] if r.get('error')],
        execution_failures=[dict(index=r['index'],runs=r['end_to_end']) for r in valid if r.get('end_to_end') and not successful(r,repeats)])
    for field,label in [('planning_and_estimation_seconds','plan'),('execution_seconds','execution'),('total_seconds','e2e')]:
        values=[1000*timing(r,field) for r in completed]
        out[label+'_mean_ms']=st.mean(values) if values else None
        out[label+'_median_ms']=median(values)
    full_details=[r.get('online_estimation_details',[]) for r in valid]
    full_details=[d for d in full_details if d]
    batch_details=[r.get('batch_details',[]) for r in valid]
    batch_details=[d for d in batch_details if d and 'prepared_inference_seconds' in d[0]]
    if full_details:
        out['sample_histogram_median_ms']=median([1000*st.median(d['sample_histogram_seconds'] for d in details) for details in full_details])
        out['prepared_full_inference_median_ms']=median([1000*st.median(d['prepared_inference_seconds'] for d in details) for details in full_details])
        out['queries_with_sample_miss']=sum(any(d['sample_misses']>0 for d in details) for details in full_details)
    if batch_details:
        out['prepared_batch_inference_median_ms']=median([1000*st.median(d['prepared_inference_seconds'] for d in details) for details in batch_details])
    return out


def sampling_filter_audit(root,dataset):
    """Compare original-parser histogram counts to independently compiled IR SQL."""
    import psycopg2
    import numpy as np
    from common import full,subset,sql,quote
    path=root/dataset/'result.json';record=json.loads(path.read_text())
    random.seed(17);np.random.seed(17)
    tables,domains,queries,compiled,*_=full.bench.study.load(dataset)
    pg=psycopg2.connect('dbname=postgres host=/tmp port=55432');pg.autocommit=True
    schema=record['metrics']['postgres_schema'];checks=[]
    try:
        with pg.cursor() as cur:
            for row in record['rows']:
                i=row['index'];query=compiled[i]
                assert row['sql']==sql(query) and row['truth']==queries[i]['truth']
                files={d['query_histogram'] for d in row.get('online_estimation_details',[]) if d.get('query_histogram')}
                if not files:
                    files={'query_'+hashlib.sha256(queries[i]['sql'].encode()).hexdigest()[:16]+'.pkl'}
                assert len(files)==1
                file=root/dataset/'online_histograms'/next(iter(files))
                data=pickle.loads(file.read_bytes())
                alias_checks=[]
                for alias_tuple,(cards,_),(generated,no_filter) in zip(data['all_aliases'],data['results'],data['all_sqls']):
                    alias=alias_tuple[0];index=ord(alias)-97
                    table,_,_,predicates=query[0][index]
                    assert no_filter==(not bool(predicates)),(dataset,i,alias,'filter presence')
                    if no_filter:
                        assert cards is None
                        alias_checks.append(dict(alias=alias,table=table,no_filter=True));continue
                    single=sql(subset(query,1<<index))
                    single=single.replace('FROM '+quote(table)+' AS ','FROM '+quote(schema)+'.'+quote(table+'_ss1d0')+' AS ',1)
                    cur.execute(single);expected=cur.fetchone()[0]
                    actual=sum(n for _,n in cards)
                    assert actual==expected,(dataset,i,alias,actual,expected,generated,single)
                    alias_checks.append(dict(alias=alias,table=table,filtered_sample_count=actual,matched=True))
                checks.append(dict(index=i,status='passed',aliases=alias_checks,histogram_file=str(file),histogram_sha256=digest(file)))
    finally: pg.close()
    # Replay any failed query with the saved histogram and original inference
    # method, without sampling or adapter inference, to identify upstream
    # numerical failures separately from tokenizer/transport failures.
    source=Path(record['metrics']['source'])
    sys.path.insert(0,str(Path(__file__).parent/'deps_factorjoin'))
    sys.path.insert(0,str(source))
    import Join_scheme.data_prepare
    model=pickle.loads(Path(record['metrics']['model_path']).read_bytes())
    model.SPERCENTAGE=1.0;model.query_sample_location=str(root/dataset/'online_histograms')
    failures=[]
    for row,check in zip(record['rows'],checks):
        if not row.get('error'): continue
        statement=re.sub(r'\ba(\d+)\b',lambda m:chr(97+int(m[1])),row['sql'].replace('"',''))
        n=len(re.findall(r'\bAS a\d+\b',row['sql']))
        native_masks=[m for m in sorted(range(1,1<<n),key=lambda m:(bin(m).count('1'),m)) if m & (m-1)]
        native_pairs=[]
        for mask in native_masks:
            members=[i for i in range(n) if mask & (1<<i)]
            native_pairs.append((chr(97+members[-1]),' '.join(chr(97+j) for j in members[:-1])))
        with warnings.catch_warnings(record=True) as recorded:
            warnings.simplefilter('always')
            bounds=model.get_cardinality_bound_all(statement,native_pairs,Path(check['histogram_file']).name)
        failures.append(dict(index=row['index'],original_method='get_cardinality_bound_all',
            native_subplan_bounds={str(mask):float(v) if math.isfinite(v) else str(v) for mask,v in zip(native_masks,bounds)},
            warnings=list(dict.fromkeys(str(w.message) for w in recorded)),adapter_error=row['error']))
    result=dict(dataset=dataset,passed=all(c['status']=='passed' for c in checks),checks=checks,native_failure_replays=failures,
        scope='Original generated-histogram counts versus independently compiled typed-IR singleton predicates on the same fixed sample tables; outside all reported timings')
    write(root/dataset/'sampling_filter_validation.json',result)
    print(dataset,'sample predicate audit:',result['passed'],flush=True)
    return result


def report(root):
    protected=json.loads((root/'preserved_sources.json').read_text())
    preservation={p:digest(Path(p))==expected for p,expected in protected.items()};assert all(preservation.values())
    jobs=json.loads((root/'jobs.json').read_text())
    assert {j['dataset'] for j in jobs}=={'stats','imdb_full','imdb_1pct'}
    reports={};pairs=[];checks=[];evidence=[]
    selected=json.loads((HERE/'results/conditional_paper_sources.json').read_text())
    for job in jobs:
        dataset=job['dataset'];new_path=Path(job.get('reused_source',root/dataset/'result.json'));new=json.loads(new_path.read_text())
        if 'reused_source' in job: assert digest(new_path)==job['source_sha256']
        assert new['status'] in ('complete','partial_failures'),(dataset,new['status'],new.get('error'))
        old_path=Path(selected[dataset]['sources']['factorjoin']['source'])
        if not old_path.is_absolute(): old_path=ROOT/old_path
        prog_path=HERE/'results/factorjoin_progressive_20261125'/dataset/'progressive.json'
        pg_path=HERE/'results/postgres_native_fixed_20261125'/dataset/'postgres/result.json'
        records=dict(historical_factorjoin=json.loads(old_path.read_text()),previous_progressive=json.loads(prog_path.read_text()),postgres=json.loads(pg_path.read_text()),new=new)
        assert len(new['rows'])==len(records['postgres']['rows'])==new['total_query_count']
        assert new['workload_sha256']==records['postgres']['workload_sha256']==records['previous_progressive']['workload_sha256']
        audited=0;successful_queries=0
        for rows in zip(*(records[k]['rows'] for k in records)):
            hr,pr,gr,nr=rows
            assert len({r['sql'] for r in rows})==len({r['truth'] for r in rows})==len({r['index'] for r in rows})==1
            if nr.get('estimate') is not None:
                value=nr['estimate'];truth=nr['truth']
                q=max(max(value,1)/max(truth,1),max(truth,1)/max(value,1))
                assert math.isclose(q,nr['qerror'],rel_tol=1e-12)
                assert len(nr['estimation_timings'])==len(nr['estimation_values'])==3
                assert all(math.isclose(value,v,rel_tol=1e-10,abs_tol=1e-7) for v in nr['estimation_values'])
            audit=nr.get('subplan_audit')
            if audit:
                assert audit['matches'];audited+=audit['subplans']
                assert audit['independent'].keys()==audit['progressive'].keys()
                for mask,value in audit['independent'].items(): assert math.isclose(value,audit['progressive'][mask],rel_tol=1e-9,abs_tol=1e-6)
            if successful(nr):
                successful_queries+=1
                assert audit is not None
                assert len(nr['all_subplan_estimation_timings'])==3
                for run in nr['end_to_end']:
                    assert run['physical_order_verified'] is not False
                    assert math.isclose(run['total_seconds'],run['planning_and_estimation_seconds']+run['execution_seconds'],rel_tol=1e-12)
                    assert run['estimator_calls']==audit['subplans']
                    for mask,value in audit['progressive'].items():
                        assert math.isclose(value,run['progressive_estimation']['estimates'][mask],rel_tol=1e-9,abs_tol=1e-6)
            pair=dict(dataset=dataset,index=nr['index'],truth=nr['truth'],new_error=nr.get('error'))
            for label,row in [('old_factorjoin',hr),('previous_progressive',pr),('postgres',gr),('new',nr)]:
                pair[label+'_estimate']=row.get('estimate');pair[label+'_qerror']=row.get('qerror')
                pair[label+'_ce_ms']=1000*row['estimation_seconds'] if row.get('estimation_seconds') is not None else None
                for field,name in [('planning_and_estimation_seconds','plan_ms'),('execution_seconds','execution_ms'),('total_seconds','e2e_ms')]:
                    pair[label+'_'+name]=1000*timing(row,field) if successful(row) or label=='old_factorjoin' and row.get('end_to_end') and all(e['status']=='ok' for e in row['end_to_end']) else None
            if successful(nr) and successful(pr):
                pair['previous_progressive_over_new_e2e']=timing(pr,'total_seconds')/timing(nr,'total_seconds')
                pair['same_order_as_previous_progressive']=pr['end_to_end'][0]['order']==nr['end_to_end'][0]['order']
            if successful(nr) and successful(gr): pair['postgres_over_new_e2e']=timing(gr,'total_seconds')/timing(nr,'total_seconds')
            pairs.append(pair)
        source_dir=new_path.parent/'artifact/source' if dataset=='stats' else Path(new['metrics']['source'])
        provenance=source_dir.parent/'source_provenance.json'
        source_checks={name:digest(source_dir/name)==sha for name,sha in json.loads(provenance.read_text())['files'].items()}
        assert all(source_checks.values()),'Upstream source changed'
        if dataset=='stats':
            manifest=json.loads((new_path.parent/'artifact/manifest.json').read_text())
            assert all(s['status']=='exited_successfully' for s in manifest['stages'])
            train=next(s['command'] for s in manifest['stages'] if s['name']=='train')
            assert train[train.index('--n_bins')+1]=='100' and train[train.index('--n_dim_dist')+1]=='2'
            model_path=new_path.parent/'artifact/models/model_stats_greedy_100.pkl'
            source_validation=dict(original_cli_stages_passed=True,source_files_unchanged=True,model_sha256=digest(model_path))
        else:
            assert new['metrics']['requested_bins_per_group']==100
            assert digest(Path(new['metrics']['model_path']))==new['metrics']['model_sha256']
            sample_audit=json.loads((root/dataset/'sampling_filter_validation.json').read_text())
            assert sample_audit['passed'],(dataset,'Sampling filter audit failed')
            source_validation=dict(source_files_unchanged=True,sampling_predicates_verified=True,
                model_sha256=new['metrics']['model_sha256'],actual_bins_per_group=new['metrics']['actual_bins_per_group'],native_failure_replays=sample_audit['native_failure_replays'])
        reports[dataset]=dict(status=new['status'],metrics={name:metrics(record) for name,record in records.items()},
            audited_subplans=audited,successful_e2e_queries=successful_queries,source_validation=source_validation,result_source=str(new_path))
        reports[dataset]['isolated_context_difference_queries']=[r['index'] for r in new['rows'] if r.get('subplan_audit',{}).get('isolated_query_mismatches')]
        valid_indices={r['index'] for r in new['rows'] if r.get('estimate') is not None}
        reports[dataset]['matched_ce_metrics']={name:metrics(dict(record,rows=[r for r in record['rows'] if r['index'] in valid_indices])) for name,record in records.items()}
        execution_indices={r['index'] for r in new['rows'] if successful(r)}
        reports[dataset]['matched_e2e_metrics']={name:metrics(dict(record,rows=[r for r in record['rows'] if r['index'] in execution_indices])) for name,record in records.items()}
        subset=[p for p in pairs if p['dataset']==dataset]
        for key in ('previous_progressive_over_new_e2e','postgres_over_new_e2e'):
            ratios=[p[key] for p in subset if key in p];reports[dataset][key]=dict(pairs=len(ratios),gmean=gmean(ratios),median=median(ratios))
        checks.append(dict(dataset=dataset,queries=len(new['rows']),audited_subplans=audited,passed=True,status=new['status']))
        for path in (new_path,old_path,prog_path,pg_path): evidence.append(dict(path=str(path),sha256=digest(path)))
    final=dict(datasets=reports,preservation=preservation,validation=checks,evidence=evidence,report_script_sha256=digest(Path(__file__)),
        caveats=['E2E uses the common optimizer and DuckDB; PostgreSQL supplies JOB samples, not final query execution.',
                 'Prior FactorJoin and PostgreSQL measurements are preserved historical cohorts, not simultaneous paired reruns.',
                 'JOB uses paper-text nominal100 bins rather than released artifact title.id=800 default; actual bins recorded.',
                 'Online JOB times include fresh sample filtering/group-by and histogram transport; prepared inference is separate.',
                 'Online histogram SQL executes sequentially on a persistent local PostgreSQL connection; the artifact materialization helper uses an eight-process pool with per-query connections. Statistical/SQL-generation functions are unchanged.',
                 'JOB-light schema/workload transfer of original JOB algorithms; not the original 113-query JOB experiment.',
                 'Original statistical routines and empty-sample rules are retained. sqlparse interfaces are adapted without changing tokens/predicates.',
                 'JOB progressive output is validated against the original API in the same full-query context; isolated-subquery bounds can differ and are retained as diagnostics.',
                 'Means use successful three-repetition queries; coverage and failures are explicit.'])
    write(root/'comparison.json',final)
    fields=list(dict.fromkeys(key for row in pairs for key in row))
    with (root/'per_query_comparison.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(pairs)
    lines=['FactorJoin paper-configuration comparison: STATS100 and JOB sampling100',
           '', 'Latency units: ms. CE and batch are medians across queries; E2E is mean of per-query medians.',
           'Method | CE/E2E coverage | Full CE | All subplans | q50 | q95 | q99 | E2E mean']
    def number(v): return '--' if v is None else f'{v:.4g}'
    labels={'historical_factorjoin':'Historical FactorJoin 200-bin BN','previous_progressive':'Previous 200-bin BN with progressive reuse','postgres':'Preserved PostgreSQL','new':'New STATS100' }
    for dataset,entry in reports.items():
        lines+=['',dataset+' ('+entry['status']+')']
        for name,m in entry['metrics'].items():
            label=('New JOB sampling100' if dataset!='stats' else 'New STATS100') if name=='new' else labels[name]
            lines.append(' | '.join([label,f"{m['ce_coverage']}/{m['e2e_coverage']} of {m['queries']}",*[number(m[k]) for k in ('ce_median_ms','batch_median_ms','q50','q95','q99','e2e_mean_ms')]]))
        m=entry['metrics']['new']
        matched=entry['matched_e2e_metrics']
        lines.append(f"Matched-success mean E2E ({matched['new']['queries']} queries): preserved PostgreSQL {number(matched['postgres']['e2e_mean_ms'])}; previous progressive {number(matched['previous_progressive']['e2e_mean_ms'])}; new {number(matched['new']['e2e_mean_ms'])}")
        matched_ce=entry['matched_ce_metrics']
        lines.append(f"Matched CE q50/q95 ({matched_ce['new']['queries']} queries): PostgreSQL {number(matched_ce['postgres']['q50'])}/{number(matched_ce['postgres']['q95'])}; previous progressive {number(matched_ce['previous_progressive']['q50'])}/{number(matched_ce['previous_progressive']['q95'])}; new {number(matched_ce['new']['q50'])}/{number(matched_ce['new']['q95'])}")
        lines.append(f"New Plan+CE / execution / E2E means: {number(m['plan_mean_ms'])} / {number(m['execution_mean_ms'])} / {number(m['e2e_mean_ms'])}")
        lines.append(f"New median E2E: {number(m['e2e_median_ms'])}; reference-audited subplans: {entry['audited_subplans']}")
        if entry['isolated_context_difference_queries']:
            lines.append('Original progressive versus isolated-query context differences: '+str(entry['isolated_context_difference_queries']))
        if 'prepared_full_inference_median_ms' in m:
            lines.append(f"Sample filtering+histogram median: {number(m['sample_histogram_median_ms'])}; prepared full inference median: {number(m['prepared_full_inference_median_ms'])}; prepared all-subplan inference median: {number(m['prepared_batch_inference_median_ms'])}")
            lines.append(f"Queries with an empty filtered sample: {m['queries_with_sample_miss']}; actual bins: {entry['source_validation']['actual_bins_per_group']}")
        for key in ('previous_progressive_over_new_e2e','postgres_over_new_e2e'):
            p=entry[key];lines.append(f"{key}: {number(p['gmean'])}x geometric mean, {p['pairs']} matched queries; above1 favors new.")
        if m['query_errors'] or m['execution_failures']:
            lines.append('Failures: '+json.dumps(dict(query_errors=m['query_errors'],execution_failures=m['execution_failures'])))
    lines+=['','Validation: workload/SQL/truth identities, repeated estimates, direct/native progressive subplans, executed counts and physical orders, original source hashes and historical result hashes checked.','', 'Limits:']+final['caveats']
    (root/'comparison.txt').write_text('\n'.join(lines)+'\n')
    validation=dict(passed=True,checks=checks,preservation=preservation,
        full_coverage=all(d['status']=='complete' for d in reports.values()),
        queries=sum(d['metrics']['new']['queries'] for d in reports.values()),
        audited_subplans=sum(d['audited_subplans'] for d in reports.values()),
        successful_e2e_executions=3*sum(d['successful_e2e_queries'] for d in reports.values()))
    write(root/'validation.json',validation)
    write(root/'completion.json',dict(status='complete' if validation['full_coverage'] else 'complete_with_reported_failures',
        resumed_checkpoint='full_scale_benchmark/results/factorjoin_paper_pipeline_checkpoint_20261125.json',validation=validation))
    print('\n'.join(lines))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--audit-sampling',action='store_true')
    args=parser.parse_args();root=args.input.resolve()
    if args.audit_sampling:
        for ds in ('imdb_full','imdb_1pct'): sampling_filter_audit(root,ds)
    report(root)


if __name__=='__main__':
    if os.environ.get('PYTHONHASHSEED')!='0':
        os.execve(sys.executable,[sys.executable,*sys.argv],dict(os.environ,PYTHONHASHSEED='0'))
    main()
