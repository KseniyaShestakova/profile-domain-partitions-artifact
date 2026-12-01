#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mode="${1:-full}"
if [[ $# -gt 0 ]]; then shift; fi
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export NUMBA_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 PYTHONHASHSEED=0
case "$mode" in
 preflight) exec .server/legacy/bin/python full_scale_benchmark/server_oracle/campaign.py --preflight "$@" ;;
 smoke) exec .server/legacy/bin/python full_scale_benchmark/server_oracle/campaign.py --output server_runs/oracle_smoke --limit 2 "$@" ;;
 full) exec .server/legacy/bin/python full_scale_benchmark/server_oracle/campaign.py --output server_runs/oracle_cardinalities --archive --stop-after "$@" ;;
 *) printf 'Usage: bash run.sh preflight|smoke|full [campaign options]\n' >&2; exit 2 ;;
esac
