#!/usr/bin/env bash
set -euo pipefail
export PATH="/root/.nvm/versions/node/v22.23.4/bin:$PATH"
BASE="/data/tianqi-1209-写作"
export DSH_HOME="$BASE/dsh-home"
PID_FILE="$BASE/logs/dsh-web.pid"
LOG_FILE="$BASE/logs/dsh-web.log"

if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "DSH web is already running (PID $(cat "$PID_FILE"))."
  grep -E "http://|https://|token=" "$LOG_FILE" | tail -n 5 || true
  exit 0
fi

mkdir -p "$BASE/logs" "$BASE/workspace"
cd "$BASE/workspace"
nohup setsid "$BASE/dsh-runtime/node_modules/.bin/dsh" web \
  --host 10.5.113.232 \
  --port 3080 \
  --no-open \
  --public-url http://10.5.113.232:3080/ \
  --trusted-host 10.5.113.232:3080 \
  --trusted-host 10.5.113.232 \
  > "$LOG_FILE" 2>&1 < /dev/null &
echo $! > "$PID_FILE"
echo "Started DSH web (PID $!). Waiting for startup..."
for i in $(seq 1 25); do
  if ss -tlnH "sport = :3080" | grep -q ":3080"; then
    echo "DSH web is listening on 10.5.113.232:3080"
    break
  fi
  sleep 1
done
tail -n 30 "$LOG_FILE"
