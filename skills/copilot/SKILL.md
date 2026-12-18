---
name: copilot
description: Worker mode for GitHub Copilot CLI. Give the task to Copilot, then check the result. Use it only if the task says to use Copilot.
---
# Copilot mode
You do not edit files yourself. Copilot edits the files, and you check the result.

## Procedure
1. Run `command -v copilot` in the repository. If the command is missing, set the status to BLOCKED and stop.
2. Write the Copilot prompt to a file in the scratchpad folder. Copy the goal, context, files, limits, docs, checks, and done condition of the task into it. Add: "Do not commit, push, or change branches."
3. Save the commit with `git rev-parse HEAD`.
4. Run this command in the repository. Set the model from the variable COPILOT_MODEL, or from the task:
   `copilot -p "$(cat <prompt file>)" -s --no-ask-user --model <model> --allow-tool=write --allow-tool='shell(<check command>)'`
   - Add one `--allow-tool` for each command in **Checks**.
5. Run `git rev-parse HEAD` again. If the commit changed, set the status to BLOCKED.
6. Run each command in **Checks** yourself. Do not trust the Copilot report. For a change that a user can see, also do the verify step of worker step 4.
7. Run `git diff --stat`. Make sure that only the files in **Files** changed.

## Limits
- Do not edit files yourself.
- Set the status to DONE only if all checks pass and only the files in **Files** changed.
- If Copilot cannot make the checks pass after one more run with the error text, set the status to BLOCKED.
- If Copilot refuses a tool, set the status to BLOCKED. Write the error.
- Do not use `--allow-all` or `--allow-all-tools`.
- Do not put private data or keys in the prompt.
