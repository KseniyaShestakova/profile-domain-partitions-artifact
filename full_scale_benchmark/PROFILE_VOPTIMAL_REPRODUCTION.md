# Reproduce the profile V-optimal comparison

The measured implementation and protocol are hashed in every result JSON. The historical build directory and reports are preserved. Current defaults remain degree-preserving spectral; the four vector variants are selectable alternatives.

Build independently (using the shared machine lock for all compilation and measurement):

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py cmake -S cpp -B cpp/build-voptimal-profile -DCARDEST_EIGEN_INCLUDE_DIR="$PWD/cpp/dependencies/eigen-3.4.0" -DCMAKE_BUILD_TYPE=Release
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py cmake --build cpp/build-voptimal-profile -j 4
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py ctest --test-dir cpp/build-voptimal-profile --output-on-failure
```

Set `CARDEST_BUILD_DIR` to the absolute path of `cpp/build-voptimal-profile`, `PYTHONPYCACHEPREFIX=/tmp/cardest_historical_pycache`, then run:

```sh
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python full_scale_benchmark/profile_voptimal_conditional.py --output full_scale_benchmark/results/profile_voptimal_cc_20261124 --build-repeats 2
multidataset_study/bc-env/bin/python full_scale_benchmark/reproduction/benchmark_exclusive.py multidataset_study/bc-env/bin/python tmp/pdfs/profile_voptimal_cc/finalize.py
```

Existing complete records are reused only if source, workload, configuration and implementation hashes agree. Changed implementations require a new output root and updated report source root. The harness writes intermediate summary/CSV/report outputs after each dataset. The finalizer audits all 42 records, creates the complete formatted Markdown/PDF and findings, checks all numeric PDF table cells, renders every PDF page, and creates a montage for visual review. It uses the bundled artifact Python for ReportLab/PyPDF, the legacy Python for NumPy/SQL audits, and system Poppler. Rendered artifacts live in `tmp/pdfs/profile_voptimal_cc`; final PDF lives in `output/pdf`.

`PROFILE_VOPTIMAL_COMPARISON.md` defines the preselected feature scaling, orders, 512-microbin approximation, timing policy and statistical limitations. `profile_voptimal_conditional.py` records hashes, raw full-precision build timings, all timed estimates, coverage, SQL checks and independent inference parity. `verify_profile_voptimal_conditional.py` checks deployed sizes/caps, source/binary evidence, maps, sample populations and every summary statistic. `report_profile_voptimal_conditional.py` formats values to three decimals using a decimal comma while preserving raw CSV precision.

Results: `results/profile_voptimal_cc_20261124/{comparison.csv,report.md,findings.md,validation.json,pdf_validation.json,historical_baseline_parity.json}`. All 14 freshly measured spectral/classical baseline runs reproduce the earlier conditional-count estimates exactly. The six native suites include an exhaustive small vector-segmentation oracle and PCA cases that distinguish equal pooled frequencies and opposing role or attribute profiles.
