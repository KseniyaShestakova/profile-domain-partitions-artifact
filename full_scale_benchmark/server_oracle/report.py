"""Execution and prepared-plan comparisons; oracle counting is never E2E-free CE."""
import json
import math
from pathlib import Path
import statistics

from contracts import digest,execution_value,save,shape


def summarize(output,registry):
    output=Path(output);datasets=[];comparisons=[]
    for dataset in registry['datasets']:
        root=output/dataset
        if not root.exists():continue
        rows=[json.loads(p.read_text()) for p in sorted(root.glob('queries/*.json'))]
        datasets.append(dict(dataset=dataset,queries_finished=len(rows),queries_expected=min(registry['datasets'][dataset]['query_count'],json.loads((output/'configuration.json').read_text())['limit'] or 10**9)))
        for baseline,reference in (('conditional','oracle'),('duckdb','oracle'),('duckdb','conditional')):
            ratios=[];changed=[];group_sums=[0.,0.];profile_failures=0;indices=[];censored=[]
            for row in rows:
                variants=row.get('variants',{});a=variants.get(reference,{}).get('timings',[]);b=variants.get(baseline,{}).get('timings',[])
                if len(a)!=3 or len(b)!=3:continue
                va=[execution_value(s) for s in a];vb=[execution_value(s) for s in b]
                if any(v is None for v in va+vb):continue
                aa=statistics.median(va);bb=statistics.median(vb)
                if aa<=0 or bb<=0:continue
                ratios.append(bb/aa);indices.append(row['index']);group_sums[0]+=aa;group_sums[1]+=bb
                if any(s.get('timed_out') for s in a+b):censored.append(row['index'])
                pa=sorted(a,key=lambda s:execution_value(s))[1].get('physical_plan');pb=sorted(b,key=lambda s:execution_value(s))[1].get('physical_plan')
                if pa is not None and pb is not None and digest(shape(pa))!=digest(shape(pb)):changed.append(row['index'])
                profile_failures+=sum(variants.get(m,{}).get('profile',{}).get('status') not in (None,'ok','failed_or_timeout') for m in (baseline,reference))
            comparisons.append(dict(dataset=dataset,baseline=baseline,reference=reference,pairs=len(ratios),query_indices=indices,
                median_execution_ratio=statistics.median(ratios) if ratios else None,
                geomean_execution_ratio=math.exp(statistics.mean(math.log(v) for v in ratios)) if ratios else None,
                workload_execution_ratio=group_sums[1]/group_sums[0] if group_sums[0] else None,
                different_plan_queries=len(changed),different_plan_query_indices=changed,censored_query_indices=censored))
    result=dict(datasets=datasets,comparisons=comparisons,
        interpretation='baseline / reference execution time; >1 means the reference is faster. Medians of three repetitions; timed-out repetitions contribute 120 seconds. Other errors excluded.',
        oracle_accounting=registry['protocol']['oracle_accounting'])
    save(output/'summary.json',result);return result
