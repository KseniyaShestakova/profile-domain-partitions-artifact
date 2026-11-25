"""Report validated original DeepDB STATS results and select manuscript sources."""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import re
import numpy as np

from repro_paths import location, artifact_path, settings, resolve, configure
configure()
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'full_scale_benchmark'))
from write_paper_results import executions
from report_sampling_ablation import distribution


def main():
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);a=p.parse_args();root=a.artifact.resolve()
    validation=json.loads((root/'validation.json').read_text())
    assert len(validation['full_query_sql_checks'])==146
    assert validation['result_max_relative_difference']<1e-10
    previous=json.loads((location('selected_sources')).read_text())['stats']
    modes=['deepdb','block','workload_block','conditional'];data={};metrics={};sources={}
    for mode in modes:
        path=root/'final/stats'/mode/'result.json';d=json.loads(path.read_text())
        assert d['stage']=='finished' and len(d['rows'])==146
        data[mode]=d;good=[r for r in d['rows'] if r.get('estimate') is not None]
        q=distribution(good);times=executions(d);m=d['metrics']
        prep=m['preprocessing_seconds'] if mode=='deepdb' else previous['metrics'][mode]['preprocessing_seconds']
        track='validated_original_rdc_stats' if mode=='deepdb' else 'validated_cpp_interleaved'
        metrics[mode]=dict(method=mode,track=track,ce_ms=d['summary']['median_estimation_ms'],
            preprocessing_seconds=prep,state_mib=m['serialized_state_bytes']/2**20,
            q50=q['p50'],q95=q['p95'],accuracy=q,
            e2e_ms=statistics.mean(times.values())*1000 if times else None,
            ce_coverage=len(good),e2e_coverage=len(times))
        sources[mode]=dict(dataset='stats',method=mode,track=track,source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            notes='Original RDC DeepDB or saved C++ state; interleaved CE/E2E under shared exclusive PRICE/DeepDB lock. C++ preprocessing retained from prior builds.')
    baseline=data['deepdb'];bt=executions(baseline);speeds=[]
    for mode in modes[1:]:
        assert [(r['index'],r['sql'],r['truth']) for r in data[mode]['rows']]==[(r['index'],r['sql'],r['truth']) for r in baseline['rows']]
        times=executions(data[mode]);ids=sorted(bt.keys()&times.keys());ratios=[bt[i]/times[i] for i in ids]
        speeds.append(dict(method=mode,matched=len(ids),geometric_mean=math.exp(statistics.mean(map(math.log,ratios))),
            median=float(np.median(ratios)),p95=float(np.quantile(ratios,.95)),pairs=[dict(index=i,speedup=bt[i]/times[i]) for i in ids]))
    old=json.loads((location('previous_deepdb')).read_text())
    ids={r['index'] for r in old['rows'] if r.get('estimate') is not None}&{r['index'] for r in baseline['rows'] if r.get('estimate') is not None}
    matched=dict(queries=len(ids),old=distribution([r for r in old['rows'] if r['index'] in ids]),new=distribution([r for r in baseline['rows'] if r['index'] in ids]))
    errors=collections.Counter(r['error'].strip().splitlines()[-1] for r in baseline['rows'] if r.get('error'))
    e2e_errors=collections.Counter(e['error'].strip().splitlines()[-1] for r in baseline['rows'] for e in r.get('end_to_end',[]) if e.get('error'))
    unsupported=sum(len(e.get('unsupported_subplans',[])) for r in baseline['rows'] for e in r.get('end_to_end',[]))
    report=dict(metrics=list(metrics.values()),speedups=speeds,sources=sources,matched_previous_accuracy=matched,
        ce_errors=dict(errors),e2e_errors=dict(e2e_errors),unsupported_subplans=unsupported,normalization_audit=validation['normalization_audit'],stock_batch_cache_difference_count=len(validation['stock_batch_cache_differences']))
    (root/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    labels=dict(deepdb='DeepDB: original RDC pipeline',block='Ours: block-only',workload_block='Ours: workload-aware',conditional='Ours: conditional counts')
    f=lambda x:'—' if x is None else f'{x:,.3f}'
    lines=['# Original DeepDB on all 146 STATS-CEB queries','',
        'The public DeepDB repository has no STATS reproduction pipeline. This run supplies the eight-table STATS schema to its original preprocessing, RDC ensemble selection and RSPN learning/inference; it uses the published JOB-light README settings without query-based tuning. It is a transfer of the original algorithm to STATS, not reproduction of a published STATS result.',
        'Pinned source: 655ada13a043a4226a239b0c0a65bcdefef87a02. Original RDC strategy: budget factor 5, at most 3 joins, 10000 RDC samples and 10000 candidate ensembles, samples_per_spn=[10000000,10000000,1000000,1000000,1000000], post_sampling_factor=[10,10,5,1,1], learning RDC threshold .3. Default interpreted inference: RDC selection, max_variants=1, overlapping and indicator merging enabled.',
        'Changes outside the estimator: STATS schema declaration; headerless CSV and numeric timestamp transport; DuckDB answers the original exact training COUNT statements instead of PostgreSQL. Two pandas sample-merge branches clear only the left index name to resolve modern pandas ambiguity. Original model-selection, sampling, learning and inference algorithms are retained.',
        'The E2E wrapper expresses direct FK–FK joins through verified PK bridges. All FK inclusion/PK uniqueness constraints and all 146 full-query transformed SQL counts are checked. Inference includes SQL serialization/parsing, RDC selection, factor preparation and evaluation. Models are warm, but answers and cross-call expectation caches are not reused.',
        'Training, validation and timing commands acquire the shared benchmark_machine.lock also used by the neighbouring PRICE run. windows.jsonl records each exclusive window. CE/E2E are freshly measured for DeepDB and all three C++ variants in one session, with method order rotated across queries and repetitions (3 of each, 60-second execution timeout). Preprocessing for C++ is retained from prior builds; DeepDB preprocessing is freshly measured and includes CSV/date conversion, training-count database construction, HDF/fanouts, RDC samples, ensemble search, model learning, exact counts and serialization. Imports/online loading are excluded.',
        'The original batch evaluator retains cross-query expectation answers; its cache key omits the individual RSPN identity. Native parity validation uses the same cleared-cross-query-cache policy as our timings. Stock cached outputs and observed cross-model cache hits are retained separately; cached and uncached predictions must not be conflated.',
        'Memory is serialized inference state, not peak RSS. C++ storage retains the prior compact serialization sizes; the older sampling states are reloaded through their equivalent text exports, while CC uses the supported packed format. These text-export bytes are not the reported compact storage size. DeepDB retains its published configuration regardless of our synopsis budget; no accuracy-based retuning. E2E is shared external optimizer planning plus DuckDB execution, not PostgreSQL native-optimizer integration.','',
        '| Method | CE ms | Prep s | State MiB | q50 | q95 | Mean E2E ms | CE/E2E coverage |','|---|---:|---:|---:|---:|---:|---:|---:|']
    for mode in modes:
        m=metrics[mode];lines.append('| '+' | '.join([labels[mode],*[f(m[k]) for k in ('ce_ms','preprocessing_seconds','state_mib','q50','q95','e2e_ms')],str(m['ce_coverage'])+'/146; '+str(m['e2e_coverage'])+'/146'])+' |')
    lines+=['','## Matched-query E2E speed-ups','','DeepDB time divided by C++ time; >1 favors C++. Ratios are computed per query, not from aggregate means.','','| Our variant | Matched | Geometric mean | Median | p95 |','|---|---:|---:|---:|---:|']
    for s in speeds:lines.append('| '+' | '.join([labels[s['method']],str(s['matched']),*[f(s[k])+'×' for k in ('geometric_mean','median','p95')]])+' |')
    n=validation['normalization_audit']
    lines+=['','## Important original-artifact normalization limitation','',
        f"The unchanged original training path stores an inner-join COUNT as full_join_size for a model trained on full-outer-join rows. For {n['relationship']}, it stores {n['stored_full_join_size']:,} whereas the independently verified full outer join has {n['exact_full_outer_join']:,} rows. The unfiltered original prediction is {n['unfiltered_original_estimate']:,.3f}, versus truth {n['exact_inner_join']:,}; it equals inner_count squared / outer_count. This is an upstream artifact normalization mismatch, not a wrapper SQL or sampling difference. We retain the requested literal pipeline and do not silently repair its model metadata. These accuracy results must not be interpreted as evidence of superiority over correctly normalized DeepDB; a separately labelled corrected-normalization experiment is needed for that claim."]
    lines+=['','## Validation and previous adaptation','',f"Validated {validation['query_subquery_checks']} distinct full/subquery predictions against the original file evaluator under the same cleared-cross-query-cache policy and all 146 full-query SQL truths. Verified {validation['verified_source_files']} source files, with only the two documented pandas edits. Skipped optimizer subplans: {unsupported}.",
        '',f"Earlier adapted DeepDB had 54/146 CE and 52/146 E2E coverage. On the {matched['queries']} shared successful CE queries, old q50/q95={matched['old']['p50']:.3f}/{matched['old']['p95']:.3f}; new={matched['new']['p50']:.3f}/{matched['new']['p95']:.3f}. Full-workload comparisons must not conflate coverage changes with accuracy improvements.",
        '',f"Stock batch cache changes {len(validation['stock_batch_cache_differences'])} of {validation['query_subquery_checks']} predictions in the validation workload. Direct tracing records {len(validation['observed_cross_model_cache_hits'])} cross-model cache hits in the prefix through the first discrepancy.",
        '',f'CE failures: {dict(errors)}. E2E failures: {dict(e2e_errors)}.']
    (root/'report.md').write_text('\n'.join(lines)+'\n')
    override_path=location('overrides')
    overrides=json.loads(override_path.read_text()) if override_path.exists() else {}
    for mode in modes:overrides.setdefault('stats',{})[mode]=dict(source=sources[mode],metrics=metrics[mode])
    override_path.write_text(json.dumps(overrides,indent=2)+'\n')
    m=metrics['deepdb'];cc=speeds[-1]
    paragraph=(r'\paragraph{Original RDC DeepDB on STATS.} '
        f"The original RDC-based construction yields {m['ce_coverage']}/146 CE and {m['e2e_coverage']}/146 E2E coverage, replacing the earlier adapted 54/52-query row. "
        f"Median/P95 q-errors are {m['q50']:.3f}/{m['q95']:.3f}; median CE latency is {m['ce_ms']:.3f} ms, preprocessing takes {m['preprocessing_seconds']:.3f} s, and serialized state occupies {m['state_mib']:.3f} MiB. "
        f"Mean E2E is {m['e2e_ms']:.3f} ms. Fresh rotated measurements with the three C++ states give CC a matched-query geometric mean speed-up of {cc['geometric_mean']:.3f} over {cc['matched']} queries. "
        'These CE/E2E measurements share an exclusive machine window; C++ build costs remain from earlier runs. The public artifact has no STATS experiment, so this applies its published JOB-light configuration to the STATS schema rather than reproducing a published STATS result. '
        'The literal training artifact also stores inner-join counts as full-outer model sizes. The audited posts--postLinks case stores 11,102 instead of 97,901 and predicts 1,258.970 for an unfiltered join with truth 11,102. This normalization mismatch is retained and disclosed; the accuracy gap is not evidence against correctly normalized DeepDB. '
        f"On {matched['queries']} shared queries, median/P95 errors change from {matched['old']['p50']:.3f}/{matched['old']['p95']:.3f} to {matched['new']['p50']:.3f}/{matched['new']['p95']:.3f}.\n")
    (ROOT/'output/pdf/block_point_deepdb_stats_update.tex').write_text(paragraph)
    # Keep the existing BayesCard discussion consistent with the refreshed
    # C++ denominators now used in the tables; its own timings remain historical.
    bayes_path=artifact_path(previous['sources']['bayescard']['source'])
    bayes=json.loads(bayes_path.read_text());bayes_times=executions(bayes)
    cc_times=executions(data['conditional']);shared=bayes_times.keys()&cc_times.keys()
    bayes_speed=math.exp(statistics.mean(math.log(bayes_times[i]/cc_times[i]) for i in shared))
    paragraph_path=ROOT/'output/pdf/block_point_bayescard_stats_update.tex'
    text=paragraph_path.read_text()
    text=re.sub(r"CC's matched-query geometric mean speed-up is [0-9.]+[.] ",
        f"CC's matched-query geometric mean speed-up is {bayes_speed:.3f} with the refreshed C++ timing cohort. ",text)
    paragraph_path.write_text(text)
    print('\n'.join(lines))

if __name__=='__main__':main()
