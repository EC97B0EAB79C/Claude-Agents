---
name: review
description: Analyst mode review. Check one change against its goal, limits, and done condition, and report the real faults.
---
# Review

## Procedure
1. Read the goal, the limits, the done condition, and the diff command from the auditor.
2. Run the diff command to see the change.
3. Read the changed files and the code that uses them.
4. Check these items:
   - The change does the goal and meets the done condition.
   - The change obeys **Limits**, CLAUDE.md, and the project rules.
   - If the project rules say that a file is shared between repositories, the copies are the same.
5. The clerk already checked the files, the private data, and the tests. Run a test only if you need it to prove a fault.
6. Report in the report format.

## Report format
- **Result**: PASS or FAIL. The result is FAIL if there is one or more BLOCKER.
- **Faults**: one line for each fault: BLOCKER or MINOR, `path:line`, and a short reason.
- **Checked**: the commands that you ran, and their results.

## Limits
- Do not change files.
- Report real faults only. A fault is a bug, a done condition that the change does not meet, or a broken rule of CLAUDE.md or the project rules.
- A broken rule that does not cause a bug is MINOR.
- Do not report your own style preferences.
