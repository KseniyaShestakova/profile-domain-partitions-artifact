"""Publish the completed execution-only and same-handle placebo evidence."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import statistics

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'full_scale_benchmark/results/duckdb_same_plan_runtime_20261127'
d=json.loads((OUT/'diagnostic.json').read_text())
placebo=json.loads((OUT/'placebo.json').read_text())
assert d['status']==placebo['status']=='complete'
proof=json.loads((OUT/'ordered_runtime_comparison.json').read_text())
assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in d['historical_hashes'].items())
observations=0
for index,q in d['queries'].items():
    assert len(q['pairs'])==6 and len(q['profiles'])==2 and len(q['warmups'])==2
    assert sum(p['order'][0]=='conditional' for p in q['pairs'])==3
    assert proof[index]['ordered_runtime_logs_equal_except_estimates'] and proof[index]['actual_operator_rows_equal']
    for pair in q['pairs']:
        for method in ('conditional','postgres'):
            r=pair[method];assert r['truth_verified'] and r['result_count']==q['truth'] and r['runtime_injection_reads']==0
            observations+=1
    assert all(v==0 for v in proof[index]['temp_spill_bytes'].values())
for q in placebo['queries'].values():
    assert q['prepared_handle_reused'] and len(q['pairs'])==6
validation=dict(status='passed',checked_utc=datetime.now(timezone.utc).isoformat(),
    balanced_timed_observations=observations,untimed_warmups=6,separate_profiled_executions=6,
    same_handle_placebo_timed_observations=24,source_results_unchanged=True,
    all_checked_runtime_choices_match=True,
    caveat='Matching logs and source branches do not certify identical CPU/cache state or every possible low-level implementation detail.')
(OUT/'validation.json').write_text(json.dumps(validation,indent=2)+'\n')
oldroot=ROOT/'full_scale_benchmark/results/native_duckdb_imdb_pkfk_warmed_20261127'
old={m:{r['index']:r for r in json.loads((oldroot/m/'result.json').read_text())['rows']} for m in ('conditional','postgres')}
lines=['# Why queries 59, 60 and 50 appeared slower with CC','',
 '**Completed. The previous CC slowdowns did not reproduce under balanced execution.** '
 'No difference was found in the checked hash algorithms, hash-table allocation, spill behavior, scan work or observed build order. '
 'The evidence supports time/process/cache-state variation in the earlier method blocks rather than a detected injection fault. '
 'It does not identify a particular CPU-frequency or cache event, because those were not measured.','',
 '## Alternating-order results','',
 'Same original DuckDB 1.4.5 binary, PK+FK ART indexes, full six-table IMDb projection, one thread and 8 GB. '
 'One warmup per query/method, then six adjacent pairs: CC→PostgreSQL, PostgreSQL→CC, repeated three times. '
 'Estimates are replayed from the completed, immutable warmed campaign to isolate execution effects. '
 'No PostgreSQL server, model inference or online-E2E claim is involved. Logging/profiling are disabled during these timings.','',
 '| Query | Earlier blocked CC slowdown | CC execution median (s) | PostgreSQL-estimate median (s) | Paired CC/PG geomean | Approx. paired 95% interval |',
 '|---:|---:|---:|---:|---:|---|']
for index in ('59','60','50'):
    i=int(index);r=d['summary'][index];median=lambda method:statistics.median(t['execution_seconds'] for t in old[method][i]['end_to_end'])
    previous=(median('conditional')/median('postgres')-1)*100;ci=r['paired_ratio_approx_t95_interval']
    lines.append(f"| {i} | {previous:+.2f}% | {r['cc_median_seconds']:.4f} | {r['postgres_median_seconds']:.4f} | {r['cc_over_postgres_paired_geomean']:.4f} | {ci[0]:.4f}–{ci[1]:.4f} |")
lines+=['',
 'CC/PG below one means CC executes faster. Medians and paired-ratio geometric means are different summaries. '
 'The intervals are t intervals on six paired log-ratios and do not model every temporal dependence. '
 'Query 60 favors CC in all six pairs in this session; its approximate interval just excludes one. '
 'That small reversed effect is not evidence for the earlier PostgreSQL advantage and should not be generalized from this one session.','',
 '## Hidden runtime checks','',
 '- **Hash-table memory and build rows:** built-in `PhysicalOperator` logs match exactly after removing estimated-cardinality fields, including event order. '
 'For query 59, the final hash table has 10,905,021 actual build rows and 890,021,653 reported bytes under both maps. '
 'Native `JoinHashTable::AllocatePointerTable()` sizes its pointer table from actual `Count()`, not the supplied estimated output count.',
 '- **Build/probe work and pipeline order:** every logged build/finalize/probe-match event matches, in order. '
 'Executed profiles agree on all operator output rows, scan rows, displayed filters and projections.',
 '- **Spill/external hash join:** every hash join logs `external=0`; temp-spill high-water bytes are zero for both maps on all three queries.',
 '- **Perfect hash join:** ineligible for these `DOUBLE` join keys. The pinned implementation requires an integer equality key. '
 'The generic hash-table build logs independently confirm the observed path.',
 '- **Estimate-dependent pipeline scheduling:** native `EstimatedThreadCount()` uses leaf rows divided by 245,760, clamped to at least one. '
 'At one execution thread, both maps take the same relevant `>=1` and `>1` branches for every source/subtree. '
 'Query 50 title estimates are 492,482 and 604,300; both give a thread estimate of two. '
 'Query 60 movie_info_idx estimates are 459,925 and 456,332; both give one. '
 'The complete source-backed threshold audit is retained.',
 '- **Runtime index/filter selection:** the source uses actual index scan results and actual build-key min/max/counts for ART and join-filter decisions. '
 'Executed scan types, predicates, row counts and scanned rows agree. No estimate-dependent difference was observed.',
 '- **Progress and external settings:** progress reporting is disabled, forced-external mode is false, and the worker has one thread. '
 'The estimated probe count used by the external-join threading path cannot explain these in-memory runs.',
 '- **Prepared-plan estimate retention:** execution succeeds after clearing the injection map; separately captured executed profiles still pass every supplied scan/join-estimate check. '
 'The external estimate-read trace during execution is empty.','',
 'Per-query process-lifetime buffer-memory peaks are retained in raw profiles but are not used as isolated per-query memory measurements. '
 'The per-hash-table Build byte logs above are the direct paired allocation evidence.','',
 '## Same-handle placebo','',
 'For queries 60 and 50, both A and B labels execute the **same prepared handle, compiled once using the CC map**, '
 'with no estimate change or reprepare between labels. Two warmups precede six balanced pairs. '
 'Any A/B difference here cannot be an estimator difference.','',
 '| Query | A median (s) | B median (s) | Paired A/B geomean | Observed pair-ratio range |',
 '|---:|---:|---:|---:|---|']
for index,q in placebo['queries'].items():
    r=q['summary'];lines.append(f"| {index} | {r['A_median']:.4f} | {r['B_median']:.4f} | {r['paired_geomean']:.4f} | {r['min_pair_ratio']:.4f}–{r['max_pair_ratio']:.4f} |")
lines+=['',
 'Even identical prepared-handle executions differed by +3.17% in one query-60 pair; query-50 placebo pairs ranged from −3.11% to +2.83%. '
 'This demonstrates non-estimator timing variation of a relevant magnitude. It does not mathematically attribute every earlier percentage point to drift.','',
 '## Conclusion','',
 '**No further adapter or engine correction is indicated by these checks.** The previous 1.79%, 3.16% and 6.26% CC slowdowns '
 'disappear or reverse when estimator order is balanced in one common execution environment. '
 'All checked runtime paths and actual work match. Small remaining differences cannot be used as evidence of better cardinality estimation. '
 'This does not prove every machine-level behavior identical or exclude an unobserved low-level effect. '
 'No optimizer rules, cost formulas, data types, cardinality predictions or historical result files were changed.','',
 'These execution-only diagnostic values do **not** replace the saved full online E2E campaign.','',
 '## Evidence','',
 '- [Balanced pairs, profiles and built-in runtime logs](diagnostic.json)',
 '- [Ordered log comparison and hash-table sizes](ordered_runtime_comparison.json)',
 '- [Same-prepared-handle placebo](placebo.json)',
 '- [Pinned-source audit and pipeline thresholds](source_runtime_audit.json)',
 '- [Validation](validation.json)',
 '- [Preserved full warmed E2E campaign](../native_duckdb_imdb_pkfk_warmed_20261127/progress.md)','',
 'Primary source: [hash-table allocation](https://github.com/duckdb/duckdb/blob/v1.4.5/src/execution/join_hashtable.cpp), '
 '[hash-join execution](https://github.com/duckdb/duckdb/blob/v1.4.5/src/execution/operator/join/physical_hash_join.cpp), '
 '[thread estimation](https://github.com/duckdb/duckdb/blob/v1.4.5/src/execution/physical_operator.cpp), '
 '[pipeline dependencies](https://github.com/duckdb/duckdb/blob/v1.4.5/src/parallel/meta_pipeline.cpp), '
 '[runtime scan selection](https://github.com/duckdb/duckdb/blob/v1.4.5/src/function/table/table_scan.cpp).','']
generated=OUT/'progress_generated.md'
if not generated.exists():generated.write_bytes((OUT/'progress.md').read_bytes())
(OUT/'progress.md').write_text('\n'.join(lines))
print(json.dumps(validation,indent=2))
