#!/bin/sh
set -eu

export PSL_OPENROUTER_COORDINATION=${PSL_OPENROUTER_COORDINATION:-1}
export PSL_WORKER_CMD_TIMEOUT=${PSL_WORKER_CMD_TIMEOUT:-180}
export PSL_WORKER_MAX_CONSECUTIVE_FAILURES=${PSL_WORKER_MAX_CONSECUTIVE_FAILURES:-10}

# The image installs this script in /app. Source checkouts keep it under scripts/.
root=$(dirname "$0")
if [ ! -f "$root/config/worker.py" ]; then root="$root/.."; fi
exec python3 "$root/config/worker.py"
