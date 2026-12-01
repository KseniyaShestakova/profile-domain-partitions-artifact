#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
if tmux has-session -t wanderjoin-budgets 2>/dev/null; then
  echo 'tmux session wanderjoin-budgets already exists; attach to it.' >&2
  exit 1
fi
# Arguments are passed to a script rather than interpolated into a tmux shell.
tmux new-session -d -s wanderjoin-budgets -c "$PWD" bash full_scale_benchmark/server_wanderjoin/pipeline.sh
echo 'Started: tmux attach -t wanderjoin-budgets'
