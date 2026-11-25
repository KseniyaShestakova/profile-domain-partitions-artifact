"""Validate and report original BayesCard STATS results; select manuscript override."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import numpy as np

from repro_paths import location, artifact_path, settings, resolve, configure
configure()
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from write_paper_results import executions
from report_sampling_ablation import distribution


def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);a=p.parse_args();root=a.artifact.resolve()
    path=root/'final/stats/bayescard/result.json';d=json.loads(path.read_text());validation=json.loads((root/'validation.json').read_text())
    assert d['stage']=='finished' and len(d['rows'])==146 and d['summary']['succeeded']==146
    assert len(validation['full_query_sql_checks'])==146 and validation['result_max_relative_difference']<1e-12
    q=distribution(d['rows']);times=executions(d);m=d['metrics']
    metrics=dict(method='bayescard',track='validated_original_constructor_fix',ce_ms=d['summary']['median_estimation_ms'],preprocessing_seconds=m['preprocessing_seconds'],state_mib=m['serialized_state_bytes']/2**20,state_bytes=m['serialized_state_bytes'],q50=q['p50'],q95=q['p95'],accuracy=q,e2e_ms=statistics.mean(times.values())*1000 if times else None,ce_coverage=146,e2e_coverage=len(times))
    source=dict(dataset='stats',method='bayescard',track='validated_original_constructor_fix',source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),source_commit=m['source_commit'],notes='Original advanced STATS notebook pipeline; original constructor explicitly receives fresh table_set=set(); PK bridge uses verified referential integrity; parser/planner/inference source unchanged.')
    override_path=location('overrides')
    overrides=json.loads(override_path.read_text()) if override_path.exists() else {}
    overrides.setdefault('stats',{})['bayescard']=dict(source=source,metrics=metrics)
    override_path.write_text(json.dumps(overrides,indent=2)+'\n')
    paper=json.loads((location('selected_sources')).read_text())['stats']
    rows=[];speeds=[]
    for method in ('block','workload_block','conditional'):
        meta=paper['sources'][method];sp=artifact_path(meta['source']);sp=sp if sp.is_absolute() else ROOT/sp
        assert hashlib.sha256(sp.read_bytes()).hexdigest()==meta['sha256'];r=json.loads(sp.read_text());rt=executions(r)
        assert [(x['index'],x['sql'],x['truth']) for x in r['rows']]==[(x['index'],x['sql'],x['truth']) for x in d['rows']]
        rows.append(dict(method=method,**{k:v for k,v in paper['metrics'][method].items() if k!='method'}))
        ids=sorted(times.keys()&rt.keys());ratios=[times[i]/rt[i] for i in ids]
        speeds.append(dict(method=method,matched=len(ids),geometric_mean=math.exp(statistics.mean(map(math.log,ratios))),median=float(np.median(ratios)),p95=float(np.quantile(ratios,.95)),pairs=[dict(index=i,speedup=times[i]/rt[i]) for i in ids]))
    rows.append(metrics)
    def f(v):return '—' if v is None else f'{v:,.3f}'
    names=dict(block='Ours: block-only',workload_block='Ours: workload-aware',conditional='Ours: capped CC',bayescard='BayesCard: original STATS pipeline + constructor fix')
    lines=['# BayesCard original STATS-CEB pipeline: 146 full queries','',
        'Original advanced branch 9a0b6abf3041cd43dc7db22353993287344496f3. Data preparation and training follow Testing/stats_training.ipynb: 11 relationship BNs, up to 10 million join rows, Chow–Liu structure learning on 200,000 rows, max_parents=1; exact-jit inference follows Testing/stats_inference.ipynb. Source code is unchanged.',
        'The literal notebook omits table_set, triggering a shared mutable Python default. Later models claim unrelated tables and some optimizer subqueries crash. The final run passes a fresh table_set=set() to each original constructor and asserts exact relationship scope. This is an explicit upstream bug workaround, not a new estimator; the literal run is retained under evaluation/. Its timing is diagnostic only (part overlapped exploratory work).',
        'CSV transport removes headers and represents dates as seconds since 2010-07-19 UTC, matching the original parser. SQL foreign-key-to-foreign-key joins are expressed through the original schema’s PK. All 11 FK relationships are checked for non-NULL inclusion and PK uniqueness on the actual source. This preserves bag counts. The original common database and shared optimizer are unchanged.',
        'The wrapper caches loaded models and streams SQL into the original query-preparation bytecode. SQL generation, parsing, factor preparation, decoding and exact-jit evaluation are included in CE. No query predictions or compiled queries are cached. Preprocessing includes data transport, original HDF/fanout construction, training and serialization; Python imports and online loading are excluded. No published planner metadata is reused.',
        'BayesCard timings are fresh; our variants reuse their preceding verified runs. Differences between timing cohorts are descriptive. Three timed CE calls and three E2E repetitions/query, 60-second execution timeout. E2E includes shared external optimizer planning plus DuckDB execution. State is serialized inference state, not peak RSS. Full 146-query workload, no held-out restriction.', '',
        '| Method | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms | CE/E2E coverage |','|---|---:|---:|---:|---:|---:|---:|---:|']
    for row in rows:
        lines.append('| '+' | '.join([names[row['method']],*[f(row[k]) for k in ('ce_ms','preprocessing_seconds','state_mib','q50','q95','e2e_ms')],f"{row['ce_coverage']}/146; {row['e2e_coverage']}/146"] )+' |')
    lines+=['','## Our E2E speed-ups over BayesCard','','Per-query BayesCard time / our time; >1 favors ours. Matched successful queries only.','','| Our variant | Matched | Geometric mean | Median | P95 |','|---|---:|---:|---:|---:|']
    for s in speeds:lines.append('| '+' | '.join([names[s['method']],str(s['matched']),*[f(s[k])+'×' for k in ('geometric_mean','median','p95')]])+' |')
    old=json.loads((location('previous_bayescard')).read_text())
    ids=[r['index'] for r in old['rows'] if r.get('estimate') is not None];newq=distribution([r for r in d['rows'] if r['index'] in ids]);oldq=distribution([r for r in old['rows'] if r['index'] in ids])
    lines+=['','## Coverage and validation', '',f"All 146 full-query estimates succeeded; {len(times)}/146 completed every E2E repetition. Validated {validation['query_subquery_checks']} distinct full/subquery predictions against the original on-disk notebook entry point and all 146 transformed full-query counts against independent SQL. Checked {validation['unchanged_source_files']} original source/notebook files byte-for-byte.",
        '',f"Earlier adapted row: 131/146 CE/E2E, q50/q95 {oldq['p50']:.3f}/{oldq['p95']:.3f}. On those same 131 queries the new pipeline has q50/q95 {newq['p50']:.3f}/{newq['p95']:.3f}; on all 146 it has {q['p50']:.3f}/{q['p95']:.3f}. Thus a change in workload coverage must not be confused with a change in accuracy on identical queries."]
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    (root/'comparison.json').write_text(json.dumps(dict(metrics=rows,speedups=speeds,source=source,matched_previous_accuracy=dict(queries=len(ids),old=oldq,new=newq)),indent=2)+'\n')
    cc_speed=next(s for s in speeds if s['method']=='conditional')
    paragraph=(r'\paragraph{Original BayesCard on STATS.} '
        f"The November 10 run completes 146/146 cardinality estimates and {len(times)}/146 E2E queries, replacing the older 131-query adapted row. "
        f"Its median/P95 q-errors are {q['p50']:.3f}/{q['p95']:.3f}, median CE latency is {metrics['ce_ms']:.3f} ms, preparation takes {metrics['preprocessing_seconds']:.3f} s, and stored state occupies {metrics['state_mib']:.3f} MiB. "
        f"Mean E2E is {metrics['e2e_ms']:.3f} ms; CC's matched-query geometric mean speed-up is {cc_speed['geometric_mean']:.3f}. "
        f"On the previously supported 131 queries, the new median/P95 errors are {newq['p50']:.3f}/{newq['p95']:.3f}, versus {oldq['p50']:.3f}/{oldq['p95']:.3f} before. "
        r'The original pipeline improves coverage, not accuracy relative to that adaptation. Its eleven original relationship models, constructor workaround and validated SQL bridge are specified in the protocol; the two pipelines must not be mixed. '
        f"All {validation['query_subquery_checks']} distinct full/subquery predictions agree with the original file-based inference entry point, and all 146 transformed full-query counts agree with independent SQL.\n")
    (ROOT/'output/pdf/block_point_bayescard_stats_update.tex').write_text(paragraph)
    print('\n'.join(lines))

if __name__=='__main__':main()
