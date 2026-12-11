#!/usr/bin/env bash
set -euo pipefail
BASE="/data/tianqi-1209-写作"
PID_FILE="$BASE/logs/feasi-engine.pid"
LOG_FILE="$BASE/logs/feasi-engine.log"
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "feasi-engine already running (PID $(cat "$PID_FILE"))."
  exit 0
fi
mkdir -p "$BASE/logs" "$BASE/workspace"
export DSH_HOME="$BASE/dsh-home"
export FEASI_ARCHIVE_DB="$BASE/workspace/archive.db"
export FEASI_WORKSPACE_ROOT="$BASE/workspace"
nohup setsid python3 "$BASE/services/feasi-engine/server.py" > "$LOG_FILE" 2>&1 < /dev/null &
echo $! > "$PID_FILE"
sleep 1
curl -sS http://127.0.0.1:18760/health; echo ""
