#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p server_runs/wanderjoin_control
exec > >(tee -a server_runs/wanderjoin_control/pipeline.log) 2>&1
bash full_scale_benchmark/server_wanderjoin/run.sh preflight
bash full_scale_benchmark/server_wanderjoin/run.sh smoke
bash full_scale_benchmark/server_wanderjoin/run.sh run --archive --stop-after
