#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if tmux has-session -t paper-experiments 2>/dev/null; then
  echo 'paper-experiments already exists; attach or inspect it before restarting.' >&2
  exit 1
fi
mkdir -p server_runs/pipeline
tmux new-session -d -s paper-experiments -c "$PWD" bash scripts/pipeline.sh
echo 'Started. Monitor: tmux attach -t paper-experiments'
