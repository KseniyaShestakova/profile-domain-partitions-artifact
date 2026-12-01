#!/usr/bin/env bash
# Fresh tiny online subsets, full models. Separate evidence from the full run.
set -euo pipefail
cd "$(dirname "$0")/../.."
# All jobs: tests portability and every original training/inference path.
# This includes full model training and can take substantially longer than CE.
exec .server/legacy/bin/python full_scale_benchmark/server_native_duckdb/runner.py run --output server_runs/native_smoke --limit 2 "$@"
