#!/usr/bin/env bash
set -euo pipefail

tier=${1:-}
if [[ $tier != lint && $tier != test && $tier != workshop ]]; then
  echo "usage: tools/gate-check.sh lint|test|workshop" >&2
  exit 2
fi

cd "$(git rev-parse --show-toplevel)"

# no-mistakes runs in worktrees where mise and the .venv are unavailable, so the
# interpreter comes from the environment, then the native 3.14 that evals/promises
# pins (Python 3.12 fails its native fsmonitor test on this host), then any 3.14, as in CI.
pinned=$HOME/.local/share/mise/installs/python/3.14.7/bin/python3.14
if [[ -n ${PSTACK_GATE_PYTHON:-} ]]; then
  py=("$PSTACK_GATE_PYTHON")
elif [[ -x $pinned ]]; then
  py=("$pinned")
else
  py=(uv run -q --no-project --python 3.14 python)
fi

if ! interpreter=$("${py[@]}" -c 'import sys; sys.version_info < (3, 14) and sys.exit(1); print(sys.executable)'); then
  echo "The gate needs Python 3.14 or later" >&2
  exit 2
fi

shim=$(mktemp -d)
trap 'rm -rf "$shim"' EXIT
printf '#!%s\nexec %q "$@"\n' "$BASH" "$interpreter" > "$shim/python3"
chmod +x "$shim/python3"
PATH=$shim:$PATH

failed=0
run() {
  local only=$1 name=$2 dir=$3
  shift 3
  [[ $only == "$tier" ]] || return 0
  if (cd "$dir" && "$@"); then
    echo "PASS $tier: $name"
  else
    echo "FAIL $tier: $name"
    failed=1
  fi
}

run lint "local Markdown links" . "${py[@]}" tools/check_doc_links.py
run lint "cross-suite references" . "${py[@]}" tools/check-cross-suite-references.py --foreign-file tools/cross-suite-foreign.txt skills
run lint "mode entry byte budget" . "${py[@]}" tools/check-mode-entry-size.py
run lint "personal paths" . "${py[@]}" tools/check-personal-paths.py
run lint "subagent bundle" . "${py[@]}" tools/generate-subagents.py --check
run lint "promise ledger" . "${py[@]}" evals/promises/ledger.py audit
run lint "promise ledger canonical form" . "${py[@]}" evals/promises/ledger.py format --check
run lint "promise evidence freshness" . "${py[@]}" evals/promises/freshness.py check --strict --quiet
run lint "skill line length" . "${py[@]}" tools/check-line-words.py
run lint "skill reference spelling" . "${py[@]}" -m unittest discover -s tools -p test_skill_references.py
run lint "skill reference advisories" . "${py[@]}" tools/skill-references.py --advisory-only

if [[ $tier == test || $tier == workshop ]]; then
  run "$tier" "Workshop launcher and runtime" . "${py[@]}" -c 'from tools.rebase_integrations import ROOT, workshop; workshop(ROOT)'
fi
run test "tools unit tests" . "${py[@]}" -m unittest discover -s tools -p 'test_*.py'
run test "promise unit tests" . "${py[@]}" -m unittest discover -s evals/promises -p 'test_*.py'
run test "poteto-mode bun install" skills/poteto-mode/scripts bun install --frozen-lockfile
run test "poteto-mode test bun install" tests/skills/poteto-mode/scripts bun install --frozen-lockfile
run test "poteto-mode bun tests" tests/skills/poteto-mode/scripts bun run test
run test "poteto-mode typecheck" tests/skills/poteto-mode/scripts bun run typecheck
run test "pr-recap bun install" skills/pr-recap/scripts/sketch bun install --frozen-lockfile
run test "pr-recap sketch tests" tests/skills/pr-recap bun run test
run test "statechart bun install" tests/skills/statechart/scripts bun install --frozen-lockfile
run test "statechart node tests" tests/skills/statechart/scripts bun run test

exit "$failed"
