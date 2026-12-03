# Complete paper source

This directory contains the author-supplied full manuscript and proof appendix
from the December 3, 2026 source archive. The entry point is `main.tex`.
The class (`acmart.cls`), local style (`pvldb.sty`), bibliography
(`references.bib`), bibliography style (`ACM-Reference-Format.bst`),
all active table inputs, and all figure PDFs are included.

From the repository root, with Tectonic installed:

```sh
python3 scripts/build_paper.py --check
python3 scripts/build_paper.py --install
```

The first command checks the 23 local dependencies used by the manuscript.
The second compiles all bibliography/reference passes, checks the logs for
missing inputs, missing characters and unresolved references, and updates
`docs/technical_report.pdf` and
the paper/release verification metadata. Standard TeX distribution packages
and fonts are supplied by Tectonic and may require an initial download.
On macOS, compilation runs under `caffeinate`.

Edits are whitespace cleanup and removal of two stale `source/`
prefixes in input paths. The proof appendix is enabled. Supplementary TPC/IMDb
tables remain supplied but commented out in `main.tex`, matching the archive.

The historical draft and its JSON audits remain unchanged under
`output/pdf/profile_partitions_clean_source/` because archived experiment
provenance pins their bytes. They are not the current manuscript.
Current source and build provenance is in `review/paper_source.json`,
`review/paper_build.json` and `review/current_paper.json`.
