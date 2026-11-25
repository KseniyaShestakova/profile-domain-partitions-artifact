"""Audit IMDb sample allocations and compare all five metrics to saved baselines."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path
from imdb_budget_sweep import CONFIGS
from report_sampling_ablation import distribution, partition_hash
from write_paper_results import executions, NAMES
from report_block_only_comparison import fmt

ROOT=Path(__file__).resolve().parents[1]
RESULTS=ROOT/'full_scale_benchmark/results'
LABELS={name:('Adaptive ' if adaptive else 'All tables ')+f'{cap:,}' for name,cap,adaptive in CONFIGS}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True)
    args=parser.parse_args();root=Path(args.input).resolve()
    protocol=json.loads((root/'protocol.json').read_text())
    # Import the existing binary reader; only saved synopses are read here.
    from common import full
    sources=[];summaries=[];diagnostics=[];partitions=set();workloads=set();lines=[
        '# Full IMDb/JOB-light sampling-budget sweep','',
        'C++ degree-preserving spectral K64, block-only square-root stratified sampling. No workload predicates. The five-metric table uses fresh seed-17 runs (three CE calls, one E2E execution, 60-second execution timeout). Accuracy is additionally repeated at seeds 23 and 41. Baseline rows reuse the previously selected evidence.',
        'Adaptive allocations use only table population: tables above 4 million rows (cast_info, movie_info, movie_keyword) receive the higher cap; title, movie_companies and movie_info_idx remain at 8192. This rule is fixed before inspecting errors. Increasing budget can change stratum coarsening, allocation and draws; samples are not nested.',
        '† = older adapted baseline. E2E averages include successful executions only; compare matched query sets when coverage differs. Baseline times are from earlier runs; small timing differences are not established improvements. State is serialized synopsis, not peak RAM. Ours preparation includes one full adapter build. BayesCard * excludes unknown planner-metadata build cost. PRICE original is accuracy-only.', '',
        '## Five metrics (seed 17)', '',
        '| Method / allocation | CE ms | Prep s | State MiB | q50 | q95 | E2E ms | CE/E2E n |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for name,cap,adaptive in CONFIGS:
        runs=[]
        for seed in (17,23,41):
            path=root/name/str(seed)/'imdb_full/ours/result.json';d=json.loads(path.read_text())
            assert d['status'] in ('complete','partial_execution_failures'),path
            assert d['summary']['succeeded']==70
            assert d['configuration']['sampling_strategy']=='block'
            partitions.add(partition_hash(path.parent/'synopsis.bin'));workloads.add(d['workload_sha256'])
            _,samples=full.read_synopsis(path.parent/'synopsis.bin')
            for t,sample in samples.items():
                expected=cap if not adaptive or t in protocol['adaptive_large_tables'] else 8192
                assert len(sample['__w'])==expected,(name,seed,t,'row cap')
                assert math.isclose(float(sample['__w'].sum()),protocol['source_rows'][t],rel_tol=1e-10),(name,seed,t,'weights')
            for table,column,value in [('movie_keyword','keyword_id',7084),
                                       ('movie_keyword','keyword_id',8200),
                                       ('movie_info_idx','info_type_id',113)]:
                diagnostics.append(dict(configuration=name,seed=seed,table=table,column=column,
                                        value=value,sample_matches=int((samples[table][column]==value).sum())))
            sources.append(dict(configuration=name,seed=seed,source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            runs.append(d)
        d=runs[0];m=d['metrics'];s=d['summary'];e=executions(d)
        values=[s['median_estimation_ms'],m['adapter_build_wall_seconds'],m['serialized_state_bytes']/2**20,
                s['median_qerror'],s['p95_qerror'],statistics.mean(e.values())*1000 if e else None]
        coverage=f"70/{len(e)}"
        lines+=['| Ours: '+LABELS[name]+' | '+' | '.join(map(fmt,values))+' | '+coverage+' |']
        rows=[r for run in runs for r in run['rows']]
        summaries.append(dict(configuration=name,metrics_seed17=values,coverage_seed17=coverage,
                              actual_sample_rows=m['actual_sample_rows'],total_sample_rows=sum(m['actual_sample_rows'].values()),
                              all_queries_three_seeds=distribution(rows),heldout_three_seeds=distribution([r for r in rows if r['index']%2]),
                              per_seed=[dict(seed=seed,**distribution(run['rows'])) for seed,run in zip((17,23,41),runs)],
                              native_preprocessing_seconds=m['preprocessing_seconds'],runtime_cache_bytes=m.get('runtime_encoded_cache_bytes')))
    assert len(partitions)==len(workloads)==1,'Partitions/workload changed'
    old=json.loads((RESULTS/'block_only_comparison_20261106/imdb_full/ours/result.json').read_text())
    fresh=json.loads((root/'cap8192/17/imdb_full/ours/result.json').read_text())
    assert all(math.isclose(a['estimate'],b['estimate'],rel_tol=1e-12,abs_tol=1e-9) for a,b in zip(old['rows'],fresh['rows']))
    baseline_sources=json.loads((RESULTS/'block_only_comparison_20261106/table_sources.json').read_text())
    for b in baseline_sources:
        if b['dataset']!='imdb_full' or b['method']=='ours':continue
        if b['source']:assert hashlib.sha256(Path(b['source']).read_bytes()).hexdigest()==b['sha256']
        label=NAMES[b['method']]
        if b['track']=='older_adapted_fallback':label+='†'
        values=list(map(fmt,b['metrics']))
        if b['method']=='bayescard' and b['track']=='validated':values[1]+='*'
        lines+=['| '+' | '.join([label,*values,b['coverage']])+' |']
        sources.append(b)
    lines+=['','## Accuracy pooled across three seeds','',
            'Quantiles below are over 210 query/seed observations, not averages of three per-seed quantiles. False zeros are counts out of 210. All runs retain the same query set.', '',
            '| Allocation | Total sampled rows | p50 | p95 | Mean | G-mean | False zeros |',
            '|---|---:|---:|---:|---:|---:|---:|']
    for s in summaries:
        a=s['all_queries_three_seeds']
        lines+=['| '+' | '.join([LABELS[s['configuration']],str(s['total_sample_rows']),*[fmt(a[k]) for k in ('p50','p95','mean','geometric_mean')],str(a['false_zeros'])])+' |']
    lines+=['','## Per-seed tail and held-out accuracy','',
            '| Allocation | Seed-17 q95 | Seed-23 q95 | Seed-41 q95 | Held-out pooled q95 | Held-out pooled G-mean |',
            '|---|---:|---:|---:|---:|---:|']
    for s in summaries:
        lines+=['| '+' | '.join([LABELS[s['configuration']],*[fmt(a['p95']) for a in s['per_seed']],fmt(s['heldout_three_seeds']['p95']),fmt(s['heldout_three_seeds']['geometric_mean'])])+' |']
    reference=summaries[0]['all_queries_three_seeds']
    doubled=next(s for s in summaries if s['configuration']=='cap16384')['all_queries_three_seeds']
    lines+=['','## Interpretation','',
        f"Doubling every table's sample lowers pooled mean q-error by {100*(1-doubled['mean']/reference['mean']):.1f}% and geometric mean by {100*(1-doubled['geometric_mean']/reference['geometric_mean']):.1f}%. Pooled p95 changes from {fmt(reference['p95'])} to {fmt(doubled['p95'])}; a larger budget does not consistently improve tail accuracy. Three seeds are a preliminary robustness check, not a significance test.",
        'Adaptive 16384 uses 25% fewer sampled rows than 16384 everywhere. It obtains similar mean error but a slightly worse geometric mean. Inference is faster in the seed-17 measurements, while E2E times show no clear gain. Small preprocessing/E2E differences need repeated timing trials.',
        'Rare-filter counts are saved in rare_filter_diagnostic.json. At 16384, keyword 7084 appears in every seed (versus only seed 23 at 8192), but keyword 8200 remains absent in every seed. This explains why avoiding some catastrophic underestimates does not eliminate false zeros. Allocations were fixed before results; the best observed allocation is not a universal optimum.',
        'The report verified all 18 sample allocations, population-weight sums, identical partition bytes and workload hashes, and reproduction of the prior seed-17 8192 predictions. Baselines were not rerun for this sweep.']
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    (root/'summary.json').write_text(json.dumps(summaries,indent=2)+'\n')
    (root/'table_sources.json').write_text(json.dumps(sources,indent=2)+'\n')
    (root/'rare_filter_diagnostic.json').write_text(json.dumps(diagnostics,indent=2)+'\n')
    print('\n'.join(lines))


if __name__=='__main__':main()
