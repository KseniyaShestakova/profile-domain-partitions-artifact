#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
exec .server/legacy/bin/python full_scale_benchmark/server_native_duckdb/runner.py run "$@"
