#!/usr/bin/env bash
set -euo pipefail
export PATH="/root/.nvm/versions/node/v22.23.4/bin:$PATH"
BASE="/data/tianqi-1209-写作"
TAG="${1:-alpha}"
echo "Stopping DSH web..."
"$BASE/scripts/stop-dsh.sh" || true
echo "Upgrading @deepseek-ai/dsh to tag/version: $TAG"
cd "$BASE/dsh-runtime"
pnpm add "@deepseek-ai/dsh@$TAG"
pnpm rebuild
echo "New version: $(./node_modules/.bin/dsh --version)"
"$BASE/scripts/start-dsh.sh"
