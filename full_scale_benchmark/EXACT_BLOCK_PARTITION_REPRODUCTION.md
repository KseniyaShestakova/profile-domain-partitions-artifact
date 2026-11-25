# Reproducing the frozen-partition exact-count diagnostic

Use the original twelve-strategy archived maps and conditional-count records. No partition fitting or old binaries are modified. The exact comparison uses the same source fixture hashes and workloads. Full protocol: EXACT_BLOCK_PARTITION_COMPARISON.md.

Compile the standalone diagnostic bridge, linked to the preserved historical static library:

```sh
mkdir -p cpp/build-exact-counts
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py /usr/bin/c++ -std=c++20 -O3 -shared -fPIC -Icpp/include cpp/tools/exact_factor_bridge.cpp cpp/build-historical/libcardest.a -o cpp/build-exact-counts/libcardest_exact.dylib
```

Set CARDEST_BUILD_DIR to the absolute path of cpp/build-historical and PYTHONPYCACHEPREFIX=/tmp/cardest_historical_pycache. Execute each command through the shared lock:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/test_exact_block_partition_comparison.py
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/exact_block_partition_comparison.py --output full_scale_benchmark/results/exact_block_partitions_20261124
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python tmp/pdfs/exact_block_partitions/finalize.py
```

The main run stores shared exact original-key factors (compressed NPZ plus SQL and NumPy validation metadata), fixed-partition hashes, old/new predictions, seven native contraction timings per query, the independent dense reference, and the signed decomposition. It runs one dataset worker at a time. Cached original-key factors are reused across partitioners. Existing complete records require unchanged implementation hashes; for modified experiments use a new output directory and adapt the report source root.

The finalizer audits all 84 records, then uses the bundled artifact Python for ReportLab/PyPDF and system Poppler for rendering. It writes comparison.csv, per_query_errors.csv, report.md, findings.md and the final PDF. It verifies every formatted table cell against extracted PDF text and renders all 16 pages. Inspect the montage and detailed pages before delivery. The PDF lives in output/pdf/exact_block_partition_comparison.pdf.

Results are under results/exact_block_partitions_20261124. validation.json covers 7 416 predictions, 846 distinct local-atom queries and every original-key count and block-factor validation. prior_exact_factor_parity.json separately confirms that all 1 474 previously fully covered strategy-query pairs reproduce the previous exact local-factor estimate within floating-point tolerance. pdf_validation.json includes final render hashes and the visual review result.

Interpretation: the exact oracle isolates partition error. The change from the earlier CC run measures local-count backend effects, including fallback sampling and prior support/budget policies. These components add in signed cardinalities, not in q-error. The exact oracle is query dependent, has no bounded shared synopsis, and its generic contraction timings exclude scanning and constructing counts. Archived build and deployment-size columns are context only, not new oracle measurements.
