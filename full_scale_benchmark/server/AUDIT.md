# Portability and fidelity audit

Target is the clean 10-page paper, not the later 12-page annotated paper. Its
main tables have 73 displayed rows; FLAT/SumRDF and later RDC rows are excluded.
The unchanged PDF hash is locked. Historical timings cannot be reproduced exactly.

## Addressed in the server harness

- Absolute `/artifact-user/...` paths in historical JSON are rebased only while
  freezing provenance. Executable recipes resolve paths against the new checkout.
- Existing reproduce.py can reload models and attribute old training times. The
  new recipes use fresh training directories and explicitly selected original
  wrappers; the generic adapted FactorJoin/BayesCard/DeepDB adapters are not used.
- Current selected-source JSON evolved after the clean paper. Only rows present
  in the target PDF are frozen, with reference results and selected metric fields.
- Legacy Python/pomegranate/pandas conflicts are isolated from Python 3.12,
  DuckDB 0.10.1 and OR-Tools used for LpBound/statistics. Shared E2E uses DuckDB 1.4.5.
- Mac binaries/virtualenvs/PostgreSQL clusters are excluded from the transfer
  bundle. Eigen and the database executables are built on the destination.
- DeepDB code generation already guards Darwin-only linker flags; Linux uses
  its existing shared-object path. The logged pandas compatibility patch remains.
- The TPC-DS loader mentions a Mac extension in provenance. It reads the locked
  generated DuckDB file; it does not load that extension on Linux. The original
  extension archive is retained only because its checksum is read by the loader.
- XDB retains its disclosed NULL rejected-walk fix. PRICE retains original
  generators, supplied column metadata and published pretrained weights.
- C++ legacy benchmark binary output is not SynopsisIO format. Block/WA compact
  their converted synopsis.txt; CC compacts its directly loadable synopsis. The
  same compact serializer is used for all three.
- Outer build time and inner algorithm time differ. The manifest freezes which
  field each clean-paper row selected; new reports use that same field.
- Fresh runs preserve full-query evaluation, including WA training queries.
  This is reproduction of the paper's scope, not a held-out-only accuracy claim.

## Remaining validation boundary

No Linux machine is available in this local preparation task. Installation and
all original baseline builds have not been executed on Linux. Package pins and
upstream C/C++ sources may expose additional platform issues. Installer failures
must remain failures until reviewed; do not downgrade fidelity automatically.
OS apt-package patch versions are not pinned; setup.log/installed package lists
and CMake records capture the actual environment. Use an OS image snapshot for
subsequent repetitions on exactly the same host environment.

Changing CPU/BLAS/compiler can alter randomized/float-sensitive partition/model
training, even with fixed seeds. Exact query/truth and source/input hashes are
required; identical q-error or wall time is not guaranteed for a fresh build.
DeepDB's normalization behavior and BayesCard zero-cardinality failure paths are
preserved. A failed original pipeline does not trigger an adapted fallback.

## TKHist extension (23 November 2026)

Seven supplied-schema TKHist jobs have been added as a separate suite. The
original 108 job definitions, all frozen datasets/input hashes and the clean
paper target are preserved. The previous manifest is retained. Author source
is pinned to db211d21b252d163cabeb8aea65cb3380969a093. The wrapper supplies
compiled predicates and aligned domain ranges, preserves the original histogram
and correction operators, and supplies bridge row count to the original two-path
product formula. More than two domains and ambiguous bridges are explicit
unsupported cases. New local results form a separate timing cohort. See
`../TKHIST.md` for settings, transport changes and validation commands.

The transfer archive also contains the updated evolving manuscripts; these do
not replace the original clean-paper hash target. Linux installation and full
server execution remain untested locally; orchestration tests do not establish
a successful Linux campaign.
