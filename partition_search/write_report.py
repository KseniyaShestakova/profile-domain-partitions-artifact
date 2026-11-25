from pathlib import Path
import json
R=Path(__file__).resolve().parent
s=json.loads((R/'selection.json').read_text())
lines=['PARTITION SEARCH — 2026-10-27','',
'OUTCOME: No algorithm retained. This is a negative result for the tested search space, not a proof that no suitable partitioner exists.',
'', 'Scope and acceptance rule',
'The source preview.pdf includes STATS, reduced IMDb/JOB-light, custom TPC-H queries, sampling controls, and synthetic mechanism studies. Its measured external point baselines include FactorJoin, BayesCard, and DuckDB. DeepDB is a reference, not a measured baseline in that preview.',
'This is a necessary-condition screen on the three packaged relational datasets: 70 IMDb queries and 53 queries at each TPC-H scale. A family must have at least one configuration per dataset with smaller payload and strictly lower median AND p95 q-error than every available baseline, for all three seeds. Additional false-zero predictions on nonempty answers disqualify it. Empty false positives are reported separately.',
'Comparisons include repaired FactorJoin, adapted BayesCard, native DuckDB, the reconstructed FactorJoin histogram-means variant, and uniform-block/actual-key sampling controls at cap8192 for all three saved seeds. SumRDF is compared only on its available 15-query equality-only IMDb subset (14 nonempty).',
'No candidate passed the necessary TPC-H SF0.1 BayesCard gate, even for a single sampling seed. Therefore no candidate was promoted to a STATS/cycle/SumRDF-expanded validation stage. STATS source tables are absent from this checkout; their archived results alone were not treated as a fresh evaluation. No all-workload superiority claim is made.',
'', 'Algorithms tested',
'1. heavy_frequency: existing heavy-singleton + frequency-rank/equal-key-count tail partition, at smaller K.',
'2. mass_balanced: heavy singletons + tail cuts balancing pooled tuple-frequency mass.',
'3. degree_bisect: heavy singletons + weighted bisecting k-means of per-key per-relation frequency vectors, RMS-scaled.',
'4. log_degree_bisect: same with log(1+frequency) features.',
'5. profile_bisect: log-scaled frequency vectors augmented with per-key attribute histograms; low-cardinality columns use categories, other numeric columns use eight quantile bins. Join-key columns are excluded from attribute histograms.',
'All methods reserve K/4 heavy singleton keys where possible. Identical feature vectors are compressed before clustering, with the number of keys retained as clustering weights. Clustering uses seed0, n_init2, max_iter100; it has no access to SQL predicates or answer labels. Degree features can collapse to identical partitions on regular data; these are not independent algorithms in that case.',
'K=32,64,128; sample caps2048,4096,8192; sampling seeds17,29,43. For each partition a full-data estimate is also computed as a bias diagnostic, not a compact synopsis.',
'', 'Measured volume and validation',
'450 configurations and 26,400 fresh query estimates; 405 sampled and 45 full-data configurations.',
'528 predictions from the original K256/cap8192 configurations were reproduced at rtol1e-8/atol1e-6 before searching.',
'135 independent SQL-vs-NumPy checks passed: first, middle, last query for each full-data partition configuration, tolerance rtol1e-9/atol1e-6.',
'No existing results or implementation were overwritten. Runners, per-query predictions, partition maps and rejected configurations are retained as audit evidence; retained_algorithms.json is the only accepted shortlist and is empty.',
'', 'Storage definition',
'Payload is retained DataFrame column-array bytes (excluding index) plus sorted-domain key arrays, int32 labels, and bucket-size arrays. The same projected source columns and scalar types are used for reference and candidates. Comparison reference is the original frequency partition K256 and stratified cap8192, rerun on those same columns. Python object overhead, allocator effects, construction scratch memory and file-compression effects are excluded. Thus this is logical numeric payload, not peak RSS or measured serialized model size.',
'The sample budget and partition size are separate: smaller K does not necessarily reduce retained row counts. At unchanged cap8192 most candidates retain slightly more rows because the existing allocator wastes less budget. Genuine payload reductions in this sweep come principally from the smaller sample cap. This is not evidence that partitioning alone compresses the sample.',
'', 'Results (q-error on nonempty answers; prediction floored at one)',
'Ranges across seeds are descriptive, not confidence intervals. The following rows are rejected diagnostics chosen by smallest worst-seed p95 among compact configurations per dataset, not recommended algorithms.']
for name,d in s['datasets'].items():
 g=min([g for g in d['groups'] if max(g['payload_ratio_range'])<1],key=lambda g:max(g['p95_range']))
 lines += ['',name, '  BayesCard: median %.9f; p95 %.9f'%(d['baselines']['bayescard']['median'],d['baselines']['bayescard']['p95']),
 f'  Diagnostic: {g["method"]}, K{g["K"]}, cap{g["budget"]}',
 '  median %.6f--%.6f; p95 %.6f--%.6f'%(*g['median_range'],*g['p95_range']),
 '  payload %.2f%% of reference'%(100*max(g['payload_ratio_range'])),
 '  Retained: NO. Full per-seed rejection reasons in selection.json.']
lines += ['', 'Interpretation',
'Per-relation frequency-vector clustering is a promising narrower result on IMDb, but it does not meet the requested all-baseline criterion. In particular, no sampled configuration beats both BayesCard metrics at TPC-H SF0.1. Full-data diagnostics can do so, but retain full tables and fail the compactness requirement. Reducing partition bias is not sufficient to remove predicate-sampling error.',
'The result suggests that satisfying the joint accuracy/storage target may require improving the predicate synopsis or sampling allocation in addition to partitioning. That is a hypothesis for further work, not an achieved result.',
'This is exploratory selection on existing, previously inspected workloads. There is no untouched test set, statistical significance claim, baseline retuning, or new author-verified FactorJoin ablation reproduction. SumRDF retains the coarse-encoding and unequal-budget caveats from preliminary_comparison/EXPERIMENT_NOTES.txt.',
'', 'Reproduction',
'From repository root:',
'  /tmp/ce_compare_env/bin/python partition_search/search.py',
'  /tmp/ce_compare_env/bin/python partition_search/select.py',
'  /tmp/ce_compare_env/bin/python partition_search/write_report.py',
'Environment snapshot: ../preliminary_comparison/requirements-observed.txt. No new dependencies were installed for this search.',
'', 'References consulted',
'https://scikit-learn.org/stable/modules/generated/sklearn.cluster.BisectingKMeans.html',
'https://doi.org/10.1145/223784.223841 (histogram optimality and heavy-frequency summaries)',
'Local baseline protocol: ../small_scale_study/preview.pdf',
'External pilot protocol: ../preliminary_comparison/EXPERIMENT_NOTES.txt']
(R/'REPORT.txt').write_text('\n'.join(lines)+'\n')
