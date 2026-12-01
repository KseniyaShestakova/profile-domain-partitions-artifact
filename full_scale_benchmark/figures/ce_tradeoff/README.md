# EC2 latency–accuracy scatter plots

Reproduce the four full-query cardinality-estimation scatter plots and their
shared two-row legend from the saved EC2 measurements. No EC2 connection,
query execution, database, or trained model is needed to render the figures.

## Run

Use Python 3.9 or newer. From this directory:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python plot.py --font-dir /path/to/linux-libertine-fonts
```

Install **Linux Libertine**, not a substitute such as Libertinus. If Matplotlib
already discovers Linux Libertine, omit `--font-dir`. Otherwise supply a directory
containing the font's regular and bold TTF/OTF files; it is searched recursively.
The macOS `~/Library/Fonts` directory is also searched. Missing fonts cause an
explicit error rather than silently changing the paper's typography. The font
files are not bundled; `provenance.json` records the regular/bold hashes used for
the original figures.

The command writes PDF, SVG and PNG versions of:

- `generated/ce_tradeoff_stats.*`
- `generated/ce_tradeoff_imdb_full.*`
- `generated/ce_tradeoff_financial.*`
- `generated/ce_tradeoff_skew.*`
- `generated/ce_tradeoff_shared_legend.*`

It also writes `generated/ce_tradeoff_style.json` with the labels, global method
IDs, colors, markers and sizes. Optional arguments are `--data PATH` and
`--output DIRECTORY`. PDF fonts are embedded; SVG text remains editable and
requires Linux Libertine on the viewing machine. Small rendering differences
can occur between Matplotlib/FreeType versions; the source numbers are fixed.

Copy the five PDFs into the paper's `figures/` directory and use `figure.tex`.
The legend has two rows of entries (stable IDs; PostgreSQL 16.15 is excluded); long entries wrap.

## Data and definitions

`server_results.json` contains the aggregate points used for these figures,
including successful-query coverage, total query counts, and the SHA-256 of
each authoritative server result. `provenance.json` records the input checksum.
These are server timings, not local estimates or the historical forced-plan
campaign. The authoritative repaired runs replace affected earlier attempts.

- X: arithmetic mean full-query CE latency in milliseconds, equal weight per
  successful estimate. This is not the sum of all connected-subplan estimates.
- Y: exp(mean(log(q-error))), with estimate and true count each floored at 1.
- Both axes are logarithmic. This summary uses all successful full-query
  estimates, without filtering by whether execution plans differ from PP.
- Serial v-optimal is excluded. WanderJoin includes only the configured 10 ms
  sampling budget; measured latency includes overhead and budget overshoot.
- IMDb FactorJoin sampling has 69/70 successful estimates. Other plotted rows
  cover their complete workloads. Failed generated IMDb DeepDB is omitted.
- The 200-bin FactorJoin variant is greedy on STATS/Financial/SKEW and
  `fixed_start_key` on IMDb; these variants have separate legend entries.
- DeepDB RDC (Python) retains the historical separate IMDb label. The other
  plotted RDC runs also use interpreted inference; this is not a compiled-vs-
  interpreted comparison. DeepDB relationship is a separate ensemble strategy.

The renderer preserves the approved Linux Libertine styling, large labels and
markers, transparent point-number backgrounds, no connector lines, and shared
method IDs/colors/markers across all datasets. It changes no measurements.

The current paper displays PostgreSQL 19 only. Internal method identifiers retain
`conditional` for PP and `wanderjoin` for the selected 10 ms row; explicit
budget metadata and source hashes prevent confusing it with the older 100 ms run.
