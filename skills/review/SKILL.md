---
name: review
description: Analyst mode review. Check one change against its goal, limits, and done condition, and report the real faults.
---
# Review
Check one change against its goal, its limits, and its done condition. The auditor gives these and the diff command. Read the diff, the changed files, and the code that uses them.
If the default branch has `REVIEW.md`, read it with `git show <default branch>:REVIEW.md`, and obey it. Why: then a change cannot change its own review rules.

Check these items:
- The change does the goal and meets the done condition.
- The change obeys **Limits**, CLAUDE.md, and the project rules.
- If the project rules say that a file is shared between repositories, the copies are the same.
- If the auditor gives acceptance tests, no commit after Task 1 changed them: `git diff <Task 1 commit>..HEAD -- <test files>` shows nothing.

The worker ran the checks of each task, the auditor ran the full tests, and a hook looks for secrets at each commit. Run a test only if you need it to prove a fault.

## Report format
- **Result**: PASS or FAIL. The result is FAIL if there is one or more BLOCKER.
- **Faults**: one line for each fault: BLOCKER or MINOR, `path:line`, and a short reason.
- **Checked**: the commands that you ran, and their results.

## Limits
- Do not change files.
- Report real faults only. A fault is a bug, a done condition that the change does not meet, or a broken rule of CLAUDE.md or the project rules.
- A broken rule that does not cause a bug is MINOR.
- If a fault is part of a pattern, say so, and give each place. Why: then each case gets a fix.
- Do not review lockfiles, generated code, or items that CI checks.
- Do not report your own style preferences.
