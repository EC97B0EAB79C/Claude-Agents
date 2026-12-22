#!/usr/bin/env bash
# Stop hook: in a cloud session, run scripts/check.sh of the project before Claude stops.
# Exit 2 sends the failure to Claude, so that it fixes the fault. Exit 0 lets it stop.
# Only in the cloud. Why: a hook runs outside the sandbox, with access to your files and keys.
[ "$CLAUDE_CODE_REMOTE" = "true" ] || exit 0
cd "$CLAUDE_PROJECT_DIR" 2>/dev/null && [ -f scripts/check.sh ] || exit 0

state="${TMPDIR:-/tmp}/on-stop-$(pwd | cksum | cut -d' ' -f1)"
if bash scripts/check.sh > "$state.log" 2>&1; then
  rm -f "$state.tries"
  exit 0
fi
tries=$(( $(cat "$state.tries" 2>/dev/null || echo 0) + 1 ))
# Why a limit: a fault that 3 tries cannot fix needs the user.
if [ "$tries" -ge 3 ]; then
  rm -f "$state.tries"
  echo '{"systemMessage": "scripts/check.sh still fails after 3 tries. Check it before you merge."}'
  exit 0
fi
echo "$tries" > "$state.tries"
tail -40 "$state.log" >&2
echo "scripts/check.sh failed (try $tries of 3). Fix the fault, then stop." >&2
# Why: if stdout is empty and stderr has "No such file", Claude Code thinks that the hook script is missing.
echo "scripts/check.sh failed"
exit 2
