"""Select both DeepDB constructions explicitly, preserving successful old runs."""
import hashlib,json,statistics,sys
from pathlib import Path
from repro_paths import ROOT,location,artifact_path,configure
configure();sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from write_paper_results import executions,DATASETS
from report_sampling_ablation import distribution
BASE=ROOT/'full_scale_benchmark/results/deepdb_configurations_20261117'

def fresh(path):
    d=json.loads(path.read_text());assert d.get('status') not in ('running','starting'),path
    validation=path.parent/'original_validation.json'
    if d.get('status')=='complete':
        assert json.loads(validation.read_text())['source_result_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()
    good=[r for r in d['rows'] if r.get('estimate') is not None];times=executions(d);q=distribution(good) if good else {}
    m=d['metrics']
    metrics=dict(ce_ms=1000*statistics.median(r['estimation_seconds'] for r in good) if good else None,
        preprocessing_seconds=m.get('adapter_build_wall_seconds',m.get('preprocessing_seconds')),
        state_mib=m['serialized_state_bytes']/2**20 if 'serialized_state_bytes' in m else None,
        q50=q.get('p50'),q95=q.get('p95'),e2e_ms=1000*statistics.mean(times.values()) if times else None,
        ce_coverage=len(good),e2e_coverage=len(times))
    return dict(source=dict(dataset=d['dataset'],method='deepdb',track='original_rdc_transfer',source=str(path.resolve()),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),notes='Original RDC pipeline; supplied schema; exact original COUNT SQL via DuckDB; known normalization mismatch retained. Disconnected schemas use independent unchanged pipelines per component.'),metrics=metrics)

def main():
    prior=json.loads((BASE/'selected_sources_before.json').read_text())
    overrides=json.loads(location('overrides').read_text())
    chosen={}
    for ds,title,total in DATASETS:
        old=prior[ds];relkey='deepdb_relationship' if 'deepdb_relationship' in old['sources'] else 'deepdb'
        assert old['sources'][relkey]['track']=='original_relationship_transfer'
        relation=dict(source=old['sources'][relkey],metrics=old['metrics'][relkey])
        overrides.setdefault(ds,{})['deepdb_relationship']=relation
        if ds in ('stats','imdb_full'):
            key='deepdb_interpreted' if ds=='imdb_full' else 'deepdb'
            rdc=dict(source=old['sources'][key],metrics=old['metrics'][key])
        else:
            path=BASE/('rdc_components' if ds=='tpch_0.01' else 'rdc')/ds/'deepdb/result.json'
            if ds=='tpcds':path=path.with_name('attempt_result.json')
            rdc=fresh(path);overrides[ds]['deepdb']=rdc
        chosen[ds]=dict(title=title,queries=total,rdc=rdc,relationship=relation)
    (BASE/'selection.json').write_text(json.dumps(chosen,indent=2)+'\n')
    location('overrides').write_text(json.dumps(overrides,indent=2)+'\n')
    from write_conditional_paper import main as write_paper
    write_paper()
    selected=json.loads(location('selected_sources').read_text())
    text=['# DeepDB: RDC and relationship construction on all seven datasets','','Both constructions use original training and inference algorithms. Existing completed measurements are reused. New RDC runs use the original database-count branch with its exact SQL executed in DuckDB. The upstream inner-count/full-outer-sample normalization mismatch is retained, not repaired. TPC-H schemas are disconnected: each component gets an independent original RDC pipeline; queries are routed to the unique containing component. The initial all-schema SF 0.01 run stalled upstream and was interrupted; its trace is retained.','','Times are CE/E2E milliseconds and preprocessing seconds; state is MiB. E2E is the arithmetic mean of per-query median repetitions over successful executions. Speed-ups are baseline/CC on matched successful queries. TPC-DS RDC was stopped during original join-sample construction at an observed 81.8 GB footprint on the 24 GB machine; its metrics are unavailable and coverage is zero, not replaced by the relationship result. RDC below uses interpreted inference for consistency; the main full-IMDb tables also retain the previous generated-C++ RDC variant.']
    report={}
    for ds,e in chosen.items():
        text+=['','## '+e['title'].replace('\\%','%'),'','| Configuration | CE ms | Prep s | MiB | q50 | q95 | E2E ms | CE/E2E coverage | CC speed-up gmean / median / p95 |','|---|---:|---:|---:|---:|---:|---:|---|---|']
        rows={}
        for mode in ('rdc','relationship'):
            key=('deepdb_interpreted' if ds=='imdb_full' else 'deepdb') if mode=='rdc' else 'deepdb_relationship'
            metrics=e[mode]['metrics'];speed=selected[ds]['speedups'].get(key,{}).get('conditional',{});rows[mode]=dict(**e[mode],speedup=speed)
            val=lambda x:'--' if x is None else f'{x:.3f}'
            text.append('| '+mode+' | '+' | '.join(val(metrics.get(k)) for k in ('ce_ms','preprocessing_seconds','state_mib','q50','q95','e2e_ms'))+f" | {metrics['ce_coverage']}/{metrics['e2e_coverage']} of {e['queries']} | "+' / '.join(val(speed.get(k)) for k in ('geometric_mean','median','p95'))+' |')
        report[ds]=rows
    (BASE/'comparison.json').write_text(json.dumps(report,indent=2)+'\n');(BASE/'REPORT.md').write_text('\n'.join(text)+'\n')
if __name__=='__main__':main()
