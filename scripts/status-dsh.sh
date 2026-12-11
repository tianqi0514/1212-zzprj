#!/usr/bin/env bash
BASE="/data/tianqi-1209-写作"
PID_FILE="$BASE/logs/dsh-web.pid"
LOG_FILE="$BASE/logs/dsh-web.log"
if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "STATUS: RUNNING (PID $(cat "$PID_FILE"))"
  ss -tlnp "sport = :3080"
  echo "--- Entry URL ---"
  grep -E "http://10\.5\.113\.232:3080" "$LOG_FILE" | tail -n 5 || true
else
  echo "STATUS: STOPPED"
fi
