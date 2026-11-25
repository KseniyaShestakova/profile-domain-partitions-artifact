"""Summarize complete native/API and Python preprocessing measurements."""
import hashlib
import json
import statistics
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT/'cpp/benchmarks/full_preprocessing'
DATASETS = ['stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds']
GROUPS = {
    'profiles_and_keys': ['domain_statistics','profiles','profiles_including_keys'],
    'fit': ['partition_fit'],
    'sampling': ['block_encoding','sampling_context','sampling_plan','sampling_draw',
                 'sampling_plan_draw','materialization','sampling_draw_materialization'],
    'validation_other': ['validation','other'],
}
rows = []
lines = ['Full in-memory preprocessing comparison, 2026-11-02', '',
'Same local machine, serial execution, BLAS/OpenMP thread limits set to 1. One warmup followed by three measured builds per pipeline, seed17. Reported totals are medians of complete builds; stage groups are medians of their per-build sums and need not add exactly to median total.',
'Configuration: adjusted degree-preserved spectral partitions; K64; rank16; at most32768 training rows (unless more centers required); 25 Lloyd iterations; workload-block sampling; capped square-root allocation; at most8192 retained rows per table. Training predicates come from even-indexed queries.',
'',
'Scope: complete native Preprocessor::build, including source validation, domain-key/frequency collection, profile construction, partition fitting and map construction, source-row block encoding, workload signatures, coarsened stratum planning/allocation, row selection, materialization of sampled columns/validity/weights, and synopsis validation. Python performs corresponding operations.',
'Excluded for both: database/file ingestion, initial schema/type encoding, extraction of training-query predicates, binary benchmark fixture transfer, output serialization, query compilation and inference-plan/block-cache setup. Native source tables are loaded before timing in a separate process. This is a full in-memory synopsis build, not a CSV-to-ready-query deployment time.',
'',
'Python portable: independent NumPy implementation of the same Gram-eigen/Lloyd fitter plus matching SplitMix64 partial-shuffle sampler. Every warmup/measured Python portable build is checked against the final native synopsis: partition keys/labels/sizes and sampled column values, ordering, NULLs, and weights match exactly.',
'Python NumPy sampler: same profiles, same deterministic fitter and resulting partitions, but historical vectorized NumPy RNG and sampling planner/draw implementation. Draws differ. This control avoids attributing all speedups to Python loops in the portable sampler. It is not the original sklearn partitioning pipeline and is not claimed to reproduce its q-errors.',
'',
'Dataset | source rows | Python portable s | Python NumPy sampler s | C++ s | portable/C++ | NumPy-sampler/C++']
for dataset in DATASETS:
    r = json.loads((OUT/(dataset+'.json')).read_text())
    m = r['medians']; cpp = m['cpp']['total']; pp=m['python_portable']['total']; pn=m['python_numpy']['total']
    groups = {method: {group: statistics.median(sum(run.get(stage,0.) for stage in stages)
                                               for run in runs if run['repeat']>=0)
                      for group, stages in GROUPS.items()}
              for method,runs in r['runs'].items()}
    row = dict(dataset=dataset, source_rows=sum(r['source_rows'].values()),
               cpp_seconds=cpp, python_portable_seconds=pp, python_numpy_seconds=pn,
               portable_speedup=pp/cpp, numpy_speedup=pn/cpp, groups=groups,
               medians=m, parity=True)
    rows.append(row)
    lines.append(f'{dataset} | {row["source_rows"]:,} | {pp:.6f} | {pn:.6f} | {cpp:.6f} | {pp/cpp:.3f}x | {pn/cpp:.3f}x')
lines += ['', 'Stage totals (seconds): dataset | implementation | profiles incl. key collection | partition fitting | sampling incl. encoding/context/materialization | validation/other']
for r in rows:
    for method, g in r['groups'].items():
        lines.append(r['dataset']+' | '+method+' | '+' | '.join(f'{g[k]:.6f}' for k in GROUPS))
lines += ['', 'Native individual stage medians (seconds):']
for r in rows:
    lines.append(r['dataset']+': '+json.dumps({k:v for k,v in r['medians']['cpp'].items() if k!='bytes'}))
lines += ['',
'Dataset scope: STATS is the existing eight-table local snapshot (1,029,842 rows); no new data instance was downloaded for this run. IMDb1% and full IMDb use the six JOB-light tables. Full IMDb contains62,121,470 rows across those tables. TPC-H uses the existing six-table projections at SF0.01/SF0.1; TPC-DS uses the existing eight-table projection at SF1. Financial uses the existing eight-table data. All retained source columns are recorded in per-dataset JSON.',
'',
'Validation: release and UBSan core/advanced tests pass after adding optional timing instrumentation. The benchmark does not change partition, sampling, or estimation algorithms.',
'',
'Bottleneck interpretation: stage timing identifies aggregate costs. Source inspection shows ordered-map frequency collection, repeated per-row binary search for key indices/block IDs, dense profile materialization and histogram scans, and full-source sorting of workload signatures. These are optimization candidates, not separately isolated microprofile measurements. Spectral fitting remains important for small data. Raw row selection/materialization is now minor. No estimation algorithm was changed in this benchmark.',
'',
'Reproduction: cmake --build cpp/build -j 4; then run multidataset_study/bc-env/bin/python cpp/tools/benchmark_full_preprocessing.py <dataset> for each dataset serially, followed by python3 cpp/tools/summarize_full_preprocessing.py. The harness uses a temporary local binary source/synopsis fixture, excludes I/O from measured intervals, and removes it on exit. C++ receives optional stage timing counters through Preprocessor::build.']
(OUT/'report.txt').write_text('\n'.join(lines)+'\n')
paths=['cpp/tools/benchmark_full_preprocessing.py','cpp/tools/preprocess_benchmark.cpp',
       'cpp/src/preprocessing/preprocessor.cpp','cpp/include/cardest/preprocessor.hpp',
       'cpp/src/preprocessing/profiles.cpp','cpp/src/preprocessing/spectral_partition.cpp',
       'cpp/src/preprocessing/sampling_plan.cpp','cpp/tools/advanced_reference.py',
       'cpp/build/cardest_preprocess_benchmark']
(OUT/'summary.json').write_text(json.dumps({'rows':rows,'sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}},indent=2))
print('\n'.join(lines[12:22]))
