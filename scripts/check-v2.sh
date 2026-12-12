#!/usr/bin/env bash
# Run only the isolated workbench, its DSH preview and synthetic unit tests.
set -euo pipefail
cd "$(dirname "$0")/.."
export npm_config_loglevel=error FEASI_JOBS_ENABLED=0 FEASI_WEKNORA_ENABLED=0
(
  cd services/feasi-engine
  "${PYTHON:-python3.11}" -B -m unittest -v \
    v2_knowledge.test_recall v2_publish.test_gate v2_schema.test_schema v2_harness.test_context
  "${PYTHON:-python3.11}" -B -m unittest discover -v -s v2_workspace -t .
)
(
  cd plugins/dsh-plugin-feasi-workbench
  if [[ ! -d node_modules ]]; then
    printf '%s\n' '请先在 plugins/dsh-plugin-feasi-workbench 运行 npm ci --ignore-scripts' >&2
    exit 1
  fi
  npm test
  npm run test:browser
  cd dsh
  npm test
  npm run test:preview
  node test/mounted.mjs
)
(
  cd services/feasi-engine
  args=()
  commit="${FEASI_CHECK_COMMIT:-$(git rev-parse --verify HEAD 2>/dev/null || true)}"
  if [[ -n "$commit" ]]; then args+=(--commit "$commit"); fi
  if [[ -n "${FEASI_CHECK_OUTPUT:-}" ]]; then args+=(--output "$FEASI_CHECK_OUTPUT"); fi
  "${PYTHON:-python3.11}" -B -m v2_workspace.acceptance ${args[@]+"${args[@]}"}
)
