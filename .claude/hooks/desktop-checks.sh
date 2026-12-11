#!/bin/bash
# Stop hook: when the working tree has uncommitted changes under desktop/,
# run the desktop lint and unit tests (about 15 seconds) before Claude finishes.
# Exit 2 sends the failure back to Claude to fix; exit 0 lets it stop.
# The Python suite is deliberately not run here: it takes over 6 minutes.

input=$(cat)
# Already continuing because of this hook: don't loop.
if echo "$input" | grep -q '"stop_hook_active": *true'; then
  exit 0
fi

repo="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$repo" || exit 0

if [ -z "$(git status --porcelain -- desktop/ 2>/dev/null)" ]; then
  exit 0
fi
if [ ! -d desktop/node_modules ]; then
  exit 0
fi

cd desktop || exit 0
log=$(mktemp)
if ! npm run lint --silent >"$log" 2>&1; then
  {
    echo "desktop lint failed (it must stay at 0 errors, see desktop/CLAUDE.md 'ESLint baseline'):"
    tail -40 "$log"
  } >&2
  rm -f "$log"
  exit 2
fi
if ! npm test --silent >"$log" 2>&1; then
  {
    echo "desktop unit tests failed (npm test in desktop/):"
    grep -E "FAIL|✗|×|AssertionError|Error:|Tests " "$log" | head -40
  } >&2
  rm -f "$log"
  exit 2
fi
rm -f "$log"
exit 0
