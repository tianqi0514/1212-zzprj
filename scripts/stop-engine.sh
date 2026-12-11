#!/usr/bin/env bash
set -euo pipefail
BASE="/data/tianqi-1209-写作"
PID_FILE="$BASE/logs/feasi-engine.pid"
if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  kill -TERM "$PID" 2>/dev/null || true
  rm -f "$PID_FILE"
  echo "Stopped feasi-engine ($PID)."
fi
