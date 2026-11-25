"""Fixed-cap, full-query-set C++ conditional-count experiments on prior datasets."""
import argparse,hashlib,json,math,statistics,subprocess,sys,time,traceback
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from common import full,sql,query_text,subset,qerror,summary
from adapters.local import Ours
from conditional_reference import read_packed,verify_summaries,HybridReference
import numpy as np
import duckdb
import optimizer
from repro_paths import location, artifact_path, configure
configure()
ROOT=Path(__file__).resolve().parents[2]
DATASETS=('imdb_1pct','financial','tpch_0.01','tpch_0.1','tpcds','stats')


def run_dataset(dataset,out,uncapped=False,reference_root=None):
    oldpath=location('block_reference')/dataset/'ours/result.json'
    old=json.loads(oldpath.read_text());budget=old['metrics']['serialized_state_bytes']
    tables,domains,queries,compiled,*_=full.bench.study.load(dataset)
    assert len(compiled)==old['total_query_count']
    for i,q in enumerate(compiled):assert (sql(q),queries[i]['truth'])==(old['rows'][i]['sql'],old['rows'][i]['truth'])
    db=duckdb.connect();db.execute('SET threads=1');db.execute("SET memory_limit='8GB'")
    for t,df in tables.items():
        db.register('input_frame',df);db.execute(f'CREATE TABLE "{t}" AS SELECT * FROM input_frame');db.unregister('input_frame')
    db.execute('ANALYZE')
    models={};records={};modes=('conditional_unlimited',) if uncapped else ('block','conditional_budget');validation={}
    target='conditional_unlimited' if uncapped else 'conditional_budget'
    reference_root=reference_root or out
    reference_model=None
    def save():
        for mode,d in records.items():
            d['summary']=summary(d['rows']);path=out/dataset/mode/'result.json';temp=path.with_suffix('.tmp');temp.write_text(json.dumps(d,indent=2,allow_nan=False)+'\n');temp.replace(path)
    try:
        for mode in modes:
            directory=out/dataset/mode;directory.mkdir(parents=True,exist_ok=False)
            config=dict(seed=17,partition_strategy='degree_preserved',preprocess_repeats=0,sampling_strategy=mode,rows_per_table=8192,table_rows={},synopsis_budget_bytes=0 if uncapped else budget)
            tick=time.perf_counter();model=Ours(tables,domains,{},directory,config);model.metrics['adapter_build_wall_seconds']=time.perf_counter()-tick
            models[mode]=model
            records[mode]=dict(dataset=dataset,method='ours',variant=mode,status='running',stage='validation',rows=[],metrics=model.metrics,
                configuration=dict(**config,execution_repeats=3,query_timeout=60),total_query_count=len(compiled),memory_cap_bytes=None if uncapped else budget,comparison_budget_bytes=budget,
                source_rows={t:len(df) for t,df in tables.items()},source_columns={t:list(df.columns) for t,df in tables.items()},
                workload_sha256=hashlib.sha256(json.dumps([(sql(q),queries[i]['truth']) for i,q in enumerate(compiled)],sort_keys=True).encode()).hexdigest(),
                timing_scope='Query serialization, C++ parsing, preparation and evaluation; no answer caching',
                end_to_end_scope='Shared external optimizer and DuckDB; methods alternate per query/repetition; three repetitions; full query set',duckdb_version=duckdb.__version__,
                previous_block_result=str(oldpath),previous_block_sha256=hashlib.sha256(oldpath.read_bytes()).hexdigest())
            if not uncapped: assert model.metrics['serialized_state_bytes']<=budget
            print('BUILD',dataset,mode,model.metrics['adapter_build_wall_seconds'],model.metrics['serialized_state_bytes'],model.metrics.get('conditional_summary_metadata'),flush=True);save()
        full_maps,samples=full.read_synopsis(reference_root/dataset/'block/synopsis.bin')
        partial,copy=read_packed(out/dataset/target/'synopsis.bin')
        if uncapped:
            from interleave_conditional_counts import Session
            reference_model=Session(reference_root/dataset/'block/synopsis.txt')
        for d,(keys,labels,sizes) in partial.items():
            original=full_maps[d];positions=np.searchsorted(original[0],keys)
            np.testing.assert_array_equal(keys,original[0][positions]);np.testing.assert_array_equal(labels,original[1][positions]);np.testing.assert_array_equal(sizes,original[2])
        for t,a in samples.items():
            for c,v in a.items():np.testing.assert_array_equal(v,copy[t][c])
        summaries,evidence=verify_summaries(db,out/dataset/target/'synopsis.bin.counts',full_maps)
        reference=HybridReference(full_maps,samples,summaries,domains)
        checks=0;fallback_checks=0;max_relative=0.;seen=set()
        for q in compiled:
            for mask in range(1,1<<len(q[0])):
                if not optimizer.connected(q,mask):continue
                sub=subset(q,mask);identity=query_text(sub)
                if identity in seen:continue
                seen.add(identity);expected=reference.estimate(sub);actual=models[target].estimate(sub)
                if expected is None:
                    np.testing.assert_allclose(actual,(reference_model if uncapped else models['block']).estimate(sub),rtol=1e-12,atol=1e-7);fallback_checks+=1
                else:
                    value,covered=expected;np.testing.assert_allclose(actual,value,rtol=1e-10,atol=1e-6)
                    assert models[target].summary_coverage(sub)['summary_atoms']==covered
                    checks+=1;max_relative=max(max_relative,abs(actual-value)/max(1,abs(value)))
        validation=dict(tables=evidence,same_samples=True,same_partition_assignments=True,same_full_block_sizes=True,budget_bytes=None if uncapped else budget,comparison_budget_bytes=budget,
                        independent_query_subquery_checks=checks,large_scope_fallback_parity_checks=fallback_checks,max_relative_error=max_relative)
        (out/dataset/'validation.json').write_text(json.dumps(validation,indent=2)+'\n')
        print('VALIDATED',dataset,checks,fallback_checks,flush=True)
        for d in records.values():d['stage']='inference_and_execution'
        for i,q in enumerate(compiled):
            rows={}
            for mode in modes:
                row=dict(index=i,truth=queries[i]['truth'],sql=sql(q),estimate=None,error=None,end_to_end=[])
                try:
                    models[mode].estimate(q);times=[];values=[]
                    for _ in range(3):
                        tick=time.perf_counter();v=models[mode].estimate(q);times.append(time.perf_counter()-tick);values.append(v)
                    if not math.isfinite(v) or v<0:raise ValueError('Invalid estimate')
                    if mode=='block':np.testing.assert_allclose(v,old['rows'][i]['estimate'],rtol=1e-12,atol=1e-8)
                    row.update(estimate=v,qerror=qerror(v,row['truth']),estimation_seconds=statistics.median(times),estimation_timings=times,estimation_values=values,
                               conditional_coverage=models[mode].summary_coverage(q))
                except Exception:row['error']=traceback.format_exc()
                records[mode]['rows'].append(row);rows[mode]=row
            for repeat in range(3):
                order=modes if (i+repeat)%2==0 else modes[::-1]
                for mode in order:
                    row=rows[mode]
                    if row['estimate'] is None or any(e['status']!='ok' for e in row['end_to_end']):continue
                    try:
                        e=optimizer.execute(db,q,models[mode],row['truth'],60);row['end_to_end'].append(e)
                        if e['total_seconds']>10:print('LONG',dataset,i,repeat,mode,e['total_seconds'],flush=True)
                    except Exception:row['end_to_end'].append(dict(status='failed_or_timeout',error=traceback.format_exc()))
            save()
            if i%10==0 or i==len(compiled)-1:print('QUERY',dataset,i,flush=True)
        for d in records.values():
            d['stage']='finished';d['status']='complete' if all(r['error'] is None and len(r['end_to_end'])==3 and all(e['status']=='ok' for e in r['end_to_end']) for r in d['rows']) else 'partial_coverage'
        save();print('DONE',dataset,{m:d['summary'] for m,d in records.items()},flush=True)
    finally:
        save()
        for m in models.values():m.close()
        if reference_model is not None:reference_model.close()
        db.close()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--dataset',choices=DATASETS);p.add_argument('--uncapped',action='store_true');p.add_argument('--reference',type=Path);a=p.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=True)
    if a.dataset:return run_dataset(a.dataset,out,a.uncapped,a.reference.resolve() if a.reference else None)
    jobs=[]
    for dataset in DATASETS:
        command=[sys.executable,__file__,'--output',str(out),'--dataset',dataset]
        if a.uncapped and not a.reference:raise ValueError('--uncapped requires --reference')
        if a.uncapped:command+=['--uncapped','--reference',str(a.reference.resolve())]
        job=dict(dataset=dataset,command=command,status='running');jobs.append(job);(out/'jobs.json').write_text(json.dumps(jobs,indent=2)+'\n')
        with (out/(dataset+'.log')).open('w') as log:child=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
        job.update(status='complete' if child.returncode==0 else 'failed',exit_code=child.returncode);(out/'jobs.json').write_text(json.dumps(jobs,indent=2)+'\n');print(job,flush=True)
        if child.returncode:raise SystemExit(child.returncode)

if __name__=='__main__':main()
