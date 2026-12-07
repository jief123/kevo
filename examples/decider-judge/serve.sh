#!/bin/bash
# Start the decider server on 127.0.0.1 in the background and wait until /health answers.
# Usage: bash serve.sh [VENV_DIR]
# Environment: DECIDER_MODEL (default StrandsAgents/strands-decider-2B-qwen3.5-v1-2610),
#              DECIDER_PORT (default 8765), DECIDER_DEVICE (default cpu), DECIDER_WAIT_S (default 900)
# Writes serve.log and serve.pid next to this script; stop with: kill "$(cat serve.pid)"
set -euo pipefail
cd "$(dirname "$0")"
VENV="${1:-.venv}"
MODEL="${DECIDER_MODEL:-StrandsAgents/strands-decider-2B-qwen3.5-v1-2610}"
PORT="${DECIDER_PORT:-8765}"
nohup setsid "$VENV/bin/strands-decider" serve "$MODEL" --host 127.0.0.1 --port "$PORT" \
  --device "${DECIDER_DEVICE:-cpu}" > serve.log 2>&1 < /dev/null &
echo $! > serve.pid
# the first start downloads the checkpoint and warms up (about 5 minutes on a 16-core CPU)
for _ in $(seq 1 $(( ${DECIDER_WAIT_S:-900} / 10 ))); do
  if curl -sf -m 3 "http://127.0.0.1:$PORT/health" > /dev/null; then
    echo "DECIDER UP: http://127.0.0.1:$PORT (pid $(cat serve.pid))"
    exit 0
  fi
  kill -0 "$(cat serve.pid)" 2> /dev/null || { echo "decider exited; see serve.log"; tail -5 serve.log; exit 1; }
  sleep 10
done
echo "decider not up after ${DECIDER_WAIT_S:-900} s; see serve.log"
exit 1
