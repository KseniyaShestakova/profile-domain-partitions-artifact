"""Summarize measured stages; never equate different sampling policies."""
import json
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'benchmarks'
python=pd.read_csv(OUT/'python.csv')
native=pd.read_csv(OUT/'cpp_inference.csv')
preprocess=pd.read_csv(OUT/'cpp_preprocessing.csv')
summary={'inference':[], 'preprocessing':{}, 'environment':json.loads((OUT/'environment.json').read_text())}
for seed in [17,29,43]:
    p=python[(python.seed==seed)&(python.stage=='total')].groupby('query')
    c=native[(native.seed==seed)&(native.stage=='total')].groupby('query')
    assert len(p)==len(c)==146
    assert (p.size()==11).all() and (c.size()==11).all()
    assert np.allclose(p.value.first(),c.value.first(),rtol=1e-8,atol=1e-6)
    pt=p.seconds.median()*1000
    ct=c.seconds.median()*1000
    summary['inference'].append(dict(seed=seed,python_median_ms=pt.median(),cpp_median_ms=ct.median(),
        python_p95_ms=pt.quantile(.95),cpp_p95_ms=ct.quantile(.95),
        median_latency_cpp_over_python=ct.median()/pt.median(),cpp_faster_queries=int((ct<pt).sum()),
        python_workload_ms=pt.sum(),cpp_workload_ms=ct.sum()))
stage_totals={stage:native[native.stage==stage].groupby(['seed','query']).seconds.median().sum()
              for stage in ['factor_build','normalization','factor_evaluate']}
summary['cpp_stage_fraction']={stage:value/sum(stage_totals.values()) for stage,value in stage_totals.items()}
for stage in ['partition','fixed_row_gather']:
    p=python[python.stage==stage].groupby('query').seconds.median().sum()*1000
    c=preprocess[preprocess.stage==stage].groupby('query').seconds.median().sum()*1000
    summary['preprocessing'][stage]={'python_ms':p,'cpp_ms':c,'cpp_over_python':c/p}
summary['different_sampling_algorithms']={
    'python_ms':python[python.stage=='python_sampling_repeated'].seconds.median()*1000,
    'cpp_ms':preprocess[preprocess.stage=='native_sampling_different_rows'].groupby('query').seconds.median().sum()*1000,
    'python_rows':sum(x['sample'] for x in json.loads((ROOT/'fixtures/manifest.json').read_text())['seeds'][0]['sample']['counts'].values()),
    'cpp_rows':int(preprocess[preprocess.stage=='native_sampling_different_rows'].groupby('query').value.first().sum())}
(OUT/'summary.json').write_text(json.dumps(summary,indent=2))
lines=['C++ / Python STATS benchmark', '',
       'Same host; release C++20 build (-O3, NDEBUG); Python/NumPy single numerical thread.',
       'Inference: identical partitions, sampled rows and weights; prepared queries for BOTH.',
       'No SQL parsing, synopsis loading, fixture export, or model construction included in inference.',
       'Two warm-up rounds + eleven timed rounds; randomized query order; processes ran serially.',
       '146 block queries x 3 sample seeds. All predictions matched rtol=1e-8, atol=1e-6.', '',
       'Seed | Python median ms | C++ median ms | Python p95 ms | C++ p95 ms | C++/Python median ratio']
for r in summary['inference']:
    lines.append(f"{r['seed']} | {r['python_median_ms']:.4f} | {r['cpp_median_ms']:.4f} | {r['python_p95_ms']:.4f} | {r['cpp_p95_ms']:.4f} | {r['median_latency_cpp_over_python']:.2f}")
lines+=['', 'C++ stage diagnostic: fractions of summed per-query median stage times (separate passes):']
lines += [f'{stage}: {fraction:.1%}' for stage,fraction in summary['cpp_stage_fraction'].items()]
lines += ['', 'Preprocessing: sum of per-domain/table median times, one warm-up + seven repeats.']
for stage,r in summary['preprocessing'].items():
    lines.append(f"{stage}: Python {r['python_ms']:.3f} ms; C++ {r['cpp_ms']:.3f} ms; C++/Python {r['cpp_over_python']:.2f}")
lines += ['', 'Partition input: identical already-collected frequencies; outputs checked against imported assignments.',
          'Fixed-row gathering: identical source data, selected row indices and weights. Native output checked against exported Python sample.',
          'Gathering excludes native validation (recorded separately). Native stores validity masks; Python uses NaN/NaT sentinels.',
          'Frequency collection and raw table ingestion are not compared: no native counterpart is implemented.', '',
          'NON-MATCHED sampling pipeline (do not interpret as same-estimator speedup):',
          json.dumps(summary['different_sampling_algorithms']),
          'Python uses the legacy approximate stratum allocation; C++ enforces a strict budget and uses a different RNG/selection algorithm.',
          'Both receive precomputed block/stratum information; Python constructs strata internally, native receives labels. Native validates full inputs.', '',
          'Bottleneck evidence and interpretation:',
          '- Factor construction dominates measured native time. Source uses per-row predicate evaluation, ordered-map key-to-block lookups and ordered-map weighted accumulation.',
          '- Python already retains block IDs and uses vectorized NumPy masks/bincount; these are compiled kernels, not Python loops.',
          '- Native partition sorting repeatedly accesses ordered-map frequencies, then constructs ordered-map assignments and validates them. Python sorts contiguous frequency arrays.',
          '- Sparse factor products create vector keys, projection vectors, tree indexes and map nodes. The current STATS shapes are small enough for efficient dense NumPy operations.',
          '- Legacy Python stratification repeatedly scans row labels for each stratum. Native groups rows once, but this comparison also changes policy and output rows.', '',
          'No inference speedup has been demonstrated for the current correctness-first C++ core.',
          'Next optimizations: retain encoded block IDs; contiguous frequency records; fused predicates with dense counting for small factors; reusable buffers; sparse/dense evaluation selection.',
          'This run covers STATS only and is not a full end-to-end preprocessing comparison or a general C++ versus Python language claim.']
(OUT/'report.txt').write_text('\n'.join(lines)+'\n')
print('\n'.join(lines))
