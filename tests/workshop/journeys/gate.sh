#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
installer=(npm)
if command -v mise >/dev/null 2>&1; then
  installer=(mise exec -- npm)
fi
"${installer[@]}" ci --ignore-scripts --no-audit --no-fund
if [[ -z ${CHROME:-} ]]; then
  node_modules/.bin/playwright install --only-shell chromium
fi
node journeys/check.mjs
