"""Five metrics and matched-query E2E ratios with original IMDb FJ/LpBound."""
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
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from write_paper_results import NAMES, executions
from report_sampling_ablation import distribution


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--factorjoin-artifact',type=Path,required=True)
    p.add_argument('--lpbound-artifact',type=Path,required=True)
    args=p.parse_args();root=args.input.resolve()
    old=json.loads((location('block_reference')/'table_sources.json').read_text())
    sources=[s.copy() for s in old if s['dataset']=='imdb_full']
    records={}
    for s in sources:
        method=s['method']
        if method in ('ours','factorjoin','lpbound'):
            path=root/'imdb_full'/method/'result.json'
            s.update(source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),track='fresh_original_pipeline' if method!='ours' else 'fresh_block_only')
        elif s['source']:
            path=artifact_path(s['source']);assert hashlib.sha256(path.read_bytes()).hexdigest()==s['sha256']
        else:continue
        d=json.loads(path.read_text())
        if s['track']=='accuracy_only_cached_pg':continue
        records[method]=d
        if method in ('ours','factorjoin','lpbound'):
            assert d['status'] in ('complete','partial_execution_failures')
            assert d['summary']['succeeded']==70
        e=executions(d);m=d['metrics'];q=d['summary']
        prep=m.get('adapter_build_wall_seconds') if method=='ours' else m.get('preprocessing_seconds')
        s['metrics']=[q['median_estimation_ms'],prep,m['serialized_state_bytes']/2**20 if m.get('serialized_state_bytes') is not None else None,q['median_qerror'],q['p95_qerror'],statistics.mean(e.values())*1000 if e else None]
        s['coverage']=f"{q['succeeded']}/{len(e)}"
    lp=json.loads((args.lpbound_artifact/'result.json').read_text())
    lp_online=records['lpbound']
    assert lp['deployment_parity'] and len(lp['rows'])==70
    assert all(math.isclose(a['estimate'],b['estimate'],rel_tol=1e-8,abs_tol=1e-8) for a,b in zip(lp['rows'],lp_online['rows'])), 'LpBound original/common parity'
    fjlog=sorted(args.factorjoin_artifact.glob('infer_*.log'))[-1].read_text()
    import re
    for percentile,value in re.findall(r'q-error (\d+)% percentile is ([0-9.eE+-]+)',fjlog):
        actual=np.quantile([r['qerror'] for r in records['factorjoin']['rows']],float(percentile)/100)
        assert math.isclose(actual,float(value),rel_tol=1e-10,abs_tol=1e-8),(percentile,actual,value)
    assert 'q-error 50%' in fjlog
    older_ours=json.loads((location('block_reference')/'imdb_full/ours/result.json').read_text())
    assert all(math.isclose(a['estimate'],b['estimate'],rel_tol=1e-12,abs_tol=1e-9) for a,b in zip(records['ours']['rows'],older_ours['rows']))
    def fmt(x):return '—' if x is None else f'{x:,.3f}'
    lines=['# Full IMDb/JOB-light: original FactorJoin and LpBound pipelines','',
           'Fresh preprocessing and online measurements for ours, FactorJoin and LpBound. Ours: C++ Eigen, degree-preserving spectral K64, block-only 8192 rows/table, seed17. Three CE calls after warmup and three E2E executions/query; 60-second timeout per execution. Other baselines retain their historical evidence. E2E uses the shared external optimizer and DuckDB, not the papers’ PostgreSQL optimizer integrations.',
           'FactorJoin: original IMDb-light CLI, fixed_start_key, 200 bins, n_dim_dist=2, get_bin_means, upstream seed0. Only raw-CSV transport is patched; original string encodings and schema retained. CLI q-error quantiles checked against online results.',
           'LpBound: original JOB-light schema, statistics generator, parser and solver, 5000 MCVs, 128 buckets, p_max10. Full online Python frontend plus OR-Tools/IPC; native LP-only validation is separate. Statistics-only deployment retains original table contents/indexes and reproduces all 70 original estimates. Stored exact base counts supply conservative singleton bounds. Preprocessing includes import/index construction, statistics and deployment export.', '',
           '| Method | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms | CE/E2E n |','|---|---:|---:|---:|---:|---:|---:|---:|']
    for s in sources:
        label=NAMES[s['method']]
        if s['method'] in ('ours','factorjoin','lpbound'):label+=' (fresh)'
        else:label+=' (historical)'
        lines.append('| '+' | '.join([label,*[fmt(v) for v in s['metrics']],s['coverage']])+' |')
    lines+=['','BayesCard preprocessing excludes unavailable published planner-metadata construction. PRICE has original-checkpoint accuracy only. FLAT and SumRDF lack comparable full-IMDb results. State is serialized inference state, not peak training RSS. Failed executions are excluded from means and explicitly reflected in coverage.','',
            '## Matched-query E2E speed-ups (baseline / ours)','',
            '| Baseline | Matched queries | Geometric mean | Median | P95 | Timing cohort |','|---|---:|---:|---:|---:|---|']
    ratios=[];ot=executions(records['ours']);orows={r['index']:r for r in records['ours']['rows']}
    for method,d in records.items():
        if method=='ours':continue
        bt=executions(d);br={r['index']:r for r in d['rows']};ids=sorted(ot.keys()&bt.keys())
        if not ids:continue
        for i in ids:assert (orows[i]['sql'],orows[i]['truth'])==(br[i]['sql'],br[i]['truth'])
        values=[bt[i]/ot[i] for i in ids]
        summary=dict(method=method,matched=len(ids),geometric_mean=math.exp(statistics.mean(map(math.log,values))),median=float(np.median(values)),p95=float(np.quantile(values,.95)),pairs=[dict(index=i,speedup=bt[i]/ot[i]) for i in ids])
        ratios.append(summary)
        lines.append('| '+' | '.join([NAMES[method],f'{len(ids)}/70',*[fmt(summary[k])+'×' for k in ('geometric_mean','median','p95')],'Fresh' if method in ('factorjoin','lpbound') else 'Historical baseline'])+' |')
    lines+=['','Ratios use each query’s median recorded E2E repetition. They are summaries of per-query speed-ups, not ratios of aggregate times. Historical comparisons are descriptive; small differences need matched repeated timing cohorts.','',
            '## Accuracy distributions for fresh runs','',
            '| Method | Median | P95 | Mean | Geometric mean | False zeros |','|---|---:|---:|---:|---:|---:|']
    for method in ('ours','factorjoin','lpbound'):
        a=distribution(records[method]['rows'])
        lines.append('| '+' | '.join([NAMES[method],*[fmt(a[k]) for k in ('p50','p95','mean','geometric_mean')],str(a['false_zeros'])])+' |')
    lines += ['', '## Earlier adapted versus original-pipeline accuracy', '',
              '| Method | Earlier median | Earlier P95 | Original median | Original P95 |',
              '|---|---:|---:|---:|---:|']
    for method in ('factorjoin','lpbound'):
        previous=next(s for s in old if s['dataset']=='imdb_full' and s['method']==method)
        fresh=records[method]['summary']
        lines.append('| '+' | '.join([NAMES[method],fmt(previous['metrics'][3]),fmt(previous['metrics'][4]),fmt(fresh['median_qerror']),fmt(fresh['p95_qerror'])])+' |')
    sql_build=sum(lp['preprocessing_stages'].values())
    lines += ['', 'FactorJoin previously used greedy bins with bin modes; the documented IMDb-light path uses fixed_start_key and bin means. LpBound previously used a generic schema without FK–PK relationships and only 100 MCVs; this run uses the original JOB-light schema and 5000 MCVs. These are material changes, not just cosmetic wrappers.',
              f'Preprocessing boundaries: ours measures adapter construction after shared data loading; FactorJoin measures the full original preprocessing/training CLI stages, including CSV I/O and serialization. LpBound includes source CSV import/index construction, setup, statistics and deployment export. Its individually timed statistics SQL totals {sql_build:.3f} seconds; the full build plus deployment is {lp["preprocessing_seconds"]:.3f} seconds. Do not interpret the table as a controlled comparison of pure computation with identical ingestion boundaries.']
    validation=args.lpbound_artifact/'native_results_normalized/validation.json'
    if validation.exists():
        native=json.loads(validation.read_text())
        lines += ['', '## Native LpBound solver check', '', json.dumps(native,indent=2), '',
                  'This solver-only figure excludes the SQL/statistics frontend and is not substituted into the full online inference column.']
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    (root/'table_sources.json').write_text(json.dumps(sources,indent=2)+'\n')
    (root/'speedups.json').write_text(json.dumps(ratios,indent=2)+'\n')
    print('\n'.join(lines))


if __name__=='__main__':main()
