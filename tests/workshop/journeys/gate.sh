#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
npm ci --ignore-scripts --no-audit --no-fund
if [[ -z ${CHROME:-} ]]; then
  node_modules/.bin/playwright install --only-shell chromium
fi
node journeys/check.mjs
