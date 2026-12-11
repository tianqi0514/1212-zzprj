#!/usr/bin/env bash
set -euo pipefail
BASE="/data/tianqi-1209-写作"
PID_FILE="$BASE/logs/dsh-web.pid"
if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" 2>/dev/null; then
    kill -TERM -- "-$PID" 2>/dev/null || kill -TERM "$PID" 2>/dev/null || true
    sleep 2
    echo "Stopped DSH web (PID $PID)."
  fi
  rm -f "$PID_FILE"
else
  echo "No PID file found."
fi
