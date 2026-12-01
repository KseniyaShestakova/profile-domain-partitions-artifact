#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
exec > >(tee -a server_runs/pipeline/pipeline.log) 2>&1
python3 scripts/reproduce.py all
