"""Summarize retained domain-index optimizations and their parity checks."""
import hashlib
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'cpp/benchmarks/index_optimized'
datasets=['stats','imdb_1pct','imdb_full','financial','tpch_0.01','tpch_0.1','tpcds']
lines=['Domain-index and profile preprocessing optimizations, 2026-11-02','',
'Final retained implementation: bounded dense/hash domain indices, direct typed column profiles, sorted-distinct signature compression, type-specialized validation. The previous row-major farthest-first fitter and optimized dense inference evaluator are retained. The feature-major initialization candidate was discarded: isolated alternating measurements were 2.2% slower on STATS and 3.2% slower on TPC-H0.1 (farthest_ablation.json). Candidate-run records are kept as experimental evidence under transposed_candidate/, not as a selectable production backend.',
'',
'Scope: full native Preprocessor::build from encoded in-memory tables to a validated synopsis. Includes domain statistics, profiles, partition fitting/output construction, block encoding, sampling contexts/plans/draws, materialization and validation. Excludes ingestion/schema encoding, training-predicate extraction, binary fixture I/O, output serialization and inference-plan setup. Single-thread numerical library settings; one warmup then three builds; K64, rank16, degree-preserved spectral, workload-block,8192 rows/table,seed17. All seven real-data configurations reuse the previous study projections; full IMDb means six JOB-light tables, and STATS is the existing local eight-table snapshot.',
'',
'Each final serialized synopsis matches the saved pre-change binary SHA256 exactly: typed sampled values, NULL validity, weights/order, keys, block labels and distinct-key sizes. Retained bytes are unchanged. Temporary domain indices do not count toward retained payload; they are discarded when preprocessing returns. New working-memory bounds are per-domain32MiB dense index plus a transient64MiB count array; sparse large-span domains use hashing. Profile construction uses valid-row indices plus one attribute scratch column instead of a full row-major source-context copy.',
'',
'Dataset | old C++ s | final C++ s | improvement | previous Python portable s | ratio vs previous Python']
summary=[]
for dataset in datasets:
 r=json.loads((OUT/(dataset+'.json')).read_text());m=r['medians'];old=m['before']['total'];new=m['after']['total']
 py=json.loads((ROOT/'cpp/benchmarks/full_preprocessing'/(dataset+'.json')).read_text())['medians']['python_portable']['total']
 assert r['bit_identical_synopsis'] and m['before']['bytes']==m['after']['bytes']
 lines.append(f'{dataset} | {old:.6f} | {new:.6f} | {old/new:.3f}x | {py:.6f} | {py/new:.3f}x')
 summary.append(dict(dataset=dataset,old_seconds=old,new_seconds=new,speedup=old/new,previous_python_seconds=py,medians=m,inference=r['inference'],query_count=r['query_count'],synopsis_sha256=r['synopsis_sha256']))
lines += ['', 'Python full-preprocessing times above are retained from the preceding comparison, not newly timed in this optimization run; its algorithm and configuration are unchanged. New inference comparisons below run the weighted Python estimator on the identical samples.', '',
'Dataset | old C++ inference ms | final C++ inference ms | Python inference ms | queries']
for r in summary:
 i=r['inference'];lines.append(f'{r["dataset"]} | {i["before"]["median_ms"]:.6f} | {i["after"]["median_ms"]:.6f} | {i["python_median_ms"]:.6f} | {r["query_count"]}')
lines += ['', 'Inference uses prepared queries and cached block IDs; median of per-query medians over seven rounds. All native estimates match the Python weighted expression at rtol1e-8/atol1e-6. Changes do not alter the evaluation kernels; small old/new timing fluctuations are not claimed as inference improvements. The optimized C++ evaluator remains faster than the measured Python evaluator on every dataset.', '', 'Final native stage medians (seconds; medians of stages need not sum exactly to median total):']
for r in summary:lines.append(r['dataset']+': '+json.dumps({k:v for k,v in r['medians']['after'].items() if k!='bytes'}))
lines += ['',
'Changed code: domain_index.hpp/domain_index.cpp introduce transient index construction and checked int64 lookup; partition.hpp/partition.cpp accept sorted arrays without reconstructing tree statistics; profiles.hpp/profiles.cpp add direct typed column profiles and bounded/deduplicated signature compression; preprocessor.cpp shares indices across construction stages and emits spectral maps directly; sample.cpp validates floating columns without redundantly scanning integer values for finiteness. CMake includes the new module. No partition objective, fitted rank/iterations, sampling allocation, RNG or inference expression changed.',
'',
'Validation: release and UBSan core/advanced tests; independent Python advanced tests; original705 fixture comparisons. New tests cover dense negative keys, sparse signed64 endpoints and keys above2^53, missing keys, NULLs, nonintegral key rejection, signature-label ordering, random typed column-profile equivalence, and all four sampling modes under frequency and spectral preprocessing.',
'',
'Reproduction: preserve the pre-change cardest_preprocess_benchmark and native library, then run cpp/tools/benchmark_index_changes.py for each dataset serially. The script currently identifies those saved binaries by /tmp/cardest_before_index_optimization and /tmp/cardest_before_index_optimization.dylib. --after-only retains earlier baseline measurements/hash (including baseline inference timing) and reruns the final executable without requiring the old binaries. Run cpp/tools/summarize_index_changes.py to regenerate this report. Saved baseline JSON remains valid after temporary binaries are removed; recreating the baseline executable requires the earlier source revision.']
(OUT/'report.txt').write_text('\n'.join(lines)+'\n')
paths=['cpp/include/cardest/domain_index.hpp','cpp/src/preprocessing/domain_index.cpp','cpp/src/preprocessing/preprocessor.cpp','cpp/src/preprocessing/profiles.cpp','cpp/src/preprocessing/partition.cpp','cpp/src/preprocessing/sample.cpp','cpp/src/preprocessing/spectral_partition.cpp','cpp/src/inference/fast_estimator.cpp','cpp/tools/benchmark_index_changes.py','cpp/build/cardest_preprocess_benchmark','cpp/build/libcardest_native.dylib']
(OUT/'summary.json').write_text(json.dumps({'datasets':summary,'queries':sum(r['query_count'] for r in summary),'sha256':{p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}},indent=2))
