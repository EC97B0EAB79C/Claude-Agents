# Claude-Agents

A set of Claude Code agents and skills. The main agent, the auditor, runs the main loop and the git operations. It reads small files itself, and a cheap agent reads large files. The other subagents think and work in their own context. Each subagent returns a short report, so the context of the auditor stays small.

Clone this repository as the `.claude` folder of a project.

```mermaid
flowchart TD
    user(["User request"]) --> auditor["<b>auditor</b> (sonnet)<br/>keeps the loop, decides, runs git"]

    researcher["<b>researcher</b> (haiku)<br/>reads large files, writes context files"]
    brainstormer["<b>brainstormer</b><br/>lens: fast, deep, web, contrarian"]
    analyst["<b>analyst</b> (sonnet or opus)<br/>mode: design, review, solve, select, nitpick"]
    worker["<b>worker</b> (haiku or sonnet)<br/>changes code and documents"]
    vaultManager["<b>vault-manager</b><br/>writes notes"]
    context[(".claude/context/<br/>large facts")]
    session[("session file and log<br/>for the user")]

    auditor -->|question| researcher
    auditor -->|topic| brainstormer
    auditor -->|mode and goal| analyst
    auditor -->|task| worker
    auditor -.->|note| vaultManager

    researcher -->|writes| context
    brainstormer -->|writes ideas| context
    context -->|read| analyst
    context -->|read| worker
    auditor -->|writes| session

    researcher -->|short facts| auditor
    analyst -->|short result| auditor
    worker -->|status| auditor
```

## The main loop

1. The auditor reads small things itself: a few files, `git log`, or an `rg` search. It sends a subagent only when that saves tokens, because each call costs a cold start and a report.
2. The researcher (haiku) reads large files and returns 150 words or fewer. It writes the long facts to `.claude/context/<name>.md`.
3. The auditor gives the path of a context file to the next agent. It does not copy the content.
4. The analyst and the worker think and work in their own context. They return a short report.
5. The worker runs the checks of its task. The auditor accepts its check results and commits the task.
6. For a fault, the auditor sends the fault to the same worker with `SendMessage`. The worker keeps its context.
7. After the last task, the auditor runs the full tests one time. For an important change, the analyst reviews the full diff one time.

## Agents

| Agent | Model | Job |
|---|---|---|
| `auditor` | sonnet | Main loop. Chooses the steps, decides from the reports, and runs the git operations: start, commit, final check, and push after approval. |
| `researcher` | haiku | Reads code, logs, documents, and the vault. Writes context files and the project profile. |
| `analyst` | sonnet, or opus for important changes | Thinks in one mode: `design` (plan), `review` (faults), `solve` (root cause), `select` (ideas), `nitpick` (polish). |
| `brainstormer` | haiku or sonnet | Gives ideas through one lens: `fast`, `deep`, `web`, or `contrarian`. |
| `worker` | from the task difficulty | Does one task. Uses GitHub Copilot CLI if the task says so. |
| `vault-manager` | sonnet | Keeps the Obsidian vault in order. |

The auditor sets the mode, the lens, the model, and the effort in each call.

## Nested subagents

The analyst, the brainstormer, and the worker can send the researcher for facts. They cannot send other agents. Each one gives the number of researcher calls in its report.
In a subagent file, Claude Code ignores the list in `Agent(...)`, so `Agent(researcher)` lets the subagent send any agent. The `agent-rules` skill is the only limit.

## Use

Start the auditor as the main agent:

```
claude --agent auditor
```

## Sessions

Each Claude Code session in a project with these files gets a session file, also when you do not use the auditor. All projects write their session files to one folder, so you can see all sessions in one place.

- The folder is `$SESSIONS_DIR`. If it is not set and the vault is linked, it is `../vault/Agent/sessions`, so Obsidian shows it on your phone. Otherwise, it is `~/.claude/agent-sessions`.
- The session file is `<project>--<branch>.md`. For a detached HEAD, for example during a rebase, the branch is `detached`. If another session that still runs owns the file of the branch, a second session gets its own file, `<project>--<branch>--<first 8 characters of the session id>.md`. A session owns a file while it works or waits for you. When a session ends, the hook clears its `Session:` line, so that the next session on the branch can take the file. Its top lines are Status, Goal, Needs you, and Name. Name is the session name: the name that you set with `/rename`, else the name that Claude Code makes. The displays show the Name in place of the Goal. If a session has no name yet, they show the Goal. In auditor sessions, its Done and Decisions lines tell what the agents did and why.
- Hooks in `settings.json` keep the file current. No AI model runs in them. A hook never prints and always ends without an error. If a hook fails, it writes one row to `~/.claude/sessions-hook.log` (`time | error | event | text`); the file moves to `sessions-hook.log.1` at 256 KB. Each `git` call in a hook stops after 3 seconds. If git fails in a git folder, the hook does not know the branch: it skips the event and writes one `git` row to the hook log.

| Hook event | What the hook does |
|---|---|
| UserPromptSubmit | Makes the session file at the first prompt, with the prompt as the Goal. Sets Status to working. If the file has auditor work with Status done, it first renames `## State` to `## Closed state`: the new prompt starts new work. In a file of an earlier session, the new session gets the prompt as the Goal (not in an auditor file) and loses the old Name. Logs the prompt. Writes the session name from the end of the transcript. |
| Stop | When Claude finishes its turn, sets Status to done. If the last reply ends with a question mark, or has no text, it sets Status to waiting for you, and a question goes in Needs you as `Question: ...`. If an agent call still runs, Status stays working, because the main agent waits for the result; the Stop after the result sets it. A question always waits for you. If a question is open, logs `answered \| - \| *`. An auditor session always waits for you. The displays also show working for a session that an older hook set to done while a call runs. Writes the session name. |
| PermissionRequest, Notification, PreToolUse (AskUserQuestion) | Sets Status to waiting for you, and writes the question in Needs you, for example `Notice: worker @a1b2c3 asks: allow Bash? npm test`. Who asks is `main`, or the agent type and the agent id of a subagent, so that two agents of one type stay apart. Logs an ask row for each question: `time \| ask \| <call id or -> \| <who> \| <question> \| `. The question has the same 100 characters as Needs you, and no other text. A Notification logs no ask if the same agent has an open question, for example the notice of a permission prompt. The idle notice "Claude is waiting for your input" asks nothing: it logs no ask and does not change Status. |
| SessionEnd | Sets Status to exited. For an auditor session with open work, it asks you to continue in a new session. Clears the `Session:` line. Logs an end for each open agent call, and `answered \| - \| *` if a question is open. |
| PreToolUse, PostToolUse, PostToolUseFailure (Agent, SendMessage) | Logs the start and the end of each agent call in `<project>--<branch>.log`. For a background call or a resume, PostToolUse logs the agent id. |
| PreToolUse (Skill) | Logs each skill load. For each agent call, the hook also logs the skills that the agent file preloads. |
| PostToolUse, PostToolUseFailure (all tools) | After you answer a question, sets Status back to working when the agent that asked (the same agent id) uses a tool again. If another agent still has an open question, Status stays waiting for you, and Needs you shows that question. If the agent has an open question, logs `time \| answered \| - \| <who> \| - \| `. The hook takes approximately 35 ms for each tool call. |
| SubagentStop | Logs the end of a background call or a resume. The hook finds the call by the agent id. |
| PreToolUse (Bash, `git`) | `check-secrets.py` stops a commit if an added line gives a key, a token, or a password a literal value: at least 8 characters with a letter and a digit. A lookup, such as `process.env.API_KEY` or `${{ secrets.TOKEN }}`, is no secret. It checks what the command commits: the staged changes, and also the working tree for `git commit -a`, for the paths of a `git commit`, and for a `git add` in the same command, new files included. It follows each `cd` and `git -C` of the command. If it cannot check, it blocks the commit too. A line with the comment `check-secrets: allow` is not checked. It is in all sessions, also without the auditor. |

- `settings.json` also has permission rules for all sessions: Claude Code asks you before each `git push`, and it blocks force-push and a push to `main` or `master`.
- Deny rules also block the actions that you cannot undo: `git reset --hard`, `git checkout -- <file>`, `git stash drop`, `git clean`, `git restore`, a merge with `gh`, and a read of `.env`. Why: a prompt rule can be lost after compaction, and a deny rule cannot. `git restore --staged` is blocked too: use `git reset <file>` to unstage a file.
  - Add a `Read(...)` line for each other secret file of a project. `git ls-files --others --ignored --exclude-standard --directory` shows the ignored files.
  - For a global install, also add `Read(~/.ssh/**)` and `Read(~/.aws/**)`.
  - A Bash rule matches only the command text. For example, `git checkout .` and `sh -c "..."` go around it. After you change the rules, start a new session and check them with `/permissions`.
- The `attribution` setting removes the `Co-Authored-By` line and the session link from commits and pull requests. Why: a setting does this each time, and a prompt rule does not.
- Each hook in `settings.json` has a timeout of 10 seconds, so a stuck hook cannot hold up a tool call. The secret check has 30 seconds, because it runs some `git` calls, each with a limit of 5 seconds. The Stop check (`on-stop.sh`) has 600 seconds, because it runs the tests. The PostToolUse matcher stays `*`: the hook resets a question after your answer and moves the heartbeat of the log on each tool event.
- Claude Code reads the hooks only when a session starts. After you change `settings.json`, start a new session.
- If the auditor makes a new branch after the first prompt, the hook moves the session file and its log to the new branch.
- Run `python3 .claude/scripts/sessions.py` to see all open sessions. Each session lists the agent calls that ended since your last prompt under Done, at most 5. A call that the session end stopped shows as exited. Add `--all` to also see the done and exited sessions. The hooks write each folder that they use to `~/.claude/agent-sessions-folders.txt`, so the script finds the sessions from any directory.
- A session with Status working and no hook event for 30 minutes shows as STALE, in the list and in the TUI (filter `f`). Then the session may be closed, for example if Claude Code stopped. Only the display shows it: the file keeps `Status: working`. A running agent call and an auditor session never show as stale. Each hook event moves the modification time of the `.log` file, and not of the `.md` file, so that Obsidian does not load the note again. The next prompt shows working again.
- DONE and EXIT look different. DONE (`✓ DONE`, cyan) means that the session finished its task. EXITED (`✕ EXITED`, grey; `✕EXIT` and dim in the TUI) means that the session was closed. The marks show also without color.
- The time after `updated`, and the order of the sessions with the same status, follow the last hook event of the session, also a tool event that changes no line of the file.
- Run `python3 .claude/scripts/sessions.py selftest` to test the hooks. It sends all hook events to `sessions.py hook` with a temporary HOME and sessions folder, and checks the exit code, stdout, Status, Needs you, and the log rows. It also tests 20 hooks at the same time, a held lock, and a write that stops half way. It prints `ok` or `FAIL` for each case, and it exits with 0 if all cases pass.
- Run `python3 .claude/scripts/sessions.py --watch` to see the sessions in real time. It draws the list again every 2 seconds. Add a number to change the interval, for example `--watch 5`. Press Ctrl+C to stop.
- The first line of each prompt goes into the session folder. If the folder is in your vault, do not put secrets in prompts.

```
web / export-csv                     WORKING          updated 05:07
  Goal       Export the monthly report as a CSV file.
  Running    worker (sonnet:medium) Task 3: write the CSV writer, 6m
             researcher (haiku:medium) Find the date format rules (from worker), 1m
  Done       04:56 worker done in 3m: Status: DONE
```

### Full-screen view

Run `python3 .claude/scripts/sessions.py tui` to see the sessions full screen, as in htop. The screen shows new data every 2 seconds. A key draws the screen again at once, but it reads the session files only when it changes the list: the search, the filter, the order, or the done and exited sessions. When you hold a key, the screen shows the result of all keys in one draw. The viewer parses the time of each log row only one time. On Windows, first run `pip install windows-curses`.

The screen has four views:
- **List**: one row for each session, with the most urgent session at the top. Under each session, a tree shows its agent calls and skill loads since the last prompt. A call that ended before the last prompt stays until you open or mark the session. Press ← (or h) to fold the tree of the selected session, and → (or l) to unfold it. Each session has three levels: folded (▸ before the title), this turn (the default, ▾), and all turns. All turns shows each of your prompts (YOU in the ST column), newest first, with the tree of its agent calls and skill loads. With t, all turns shows only the turns with a running agent. The viewer keeps the level of each session until it stops. The panel under the list shows the selected session: the goal, what it needs from you, the last result, and the last item of Done and Decisions. If the terminal is narrower than 100 columns, the list shows one card for each session.
- **Tree rows in the list**: the ST column shows AGENT for a subagent call and SKILL for a skill load. AGENT is white on blue while the agent runs, blue when it is done, and red when it failed or the session ended it (exited). A call that an agent started is under that agent. ▶ shows a running call, ✓ shows a call that is done, and ✗ shows a failed or exited call. ◆ shows a skill under the agent that loaded it. The skills that an agent file preloads are on one line. The color of the agent name shows the model: cyan for haiku, blue for sonnet, magenta for opus, and green for fable. The model is the model that ran the call, also for a call with the default model.
- **Running agents** (key g): all running agents of all sessions in one list, the longest run first. The columns are the agent, its model and effort, the session title, the task, and the run time. Below 100 columns, the task is dropped, and below 36 columns the model too. A line below the list names the open sessions that run no agent. Done and waiting agents are not listed.
- **Waiting inbox** (key n): only the sessions that wait for you, the longest wait first. Each entry shows the wait time and the time it began, the goal, all open questions (the ask rows after your last prompt without an answered row, else the Needs you text of an older log), and the agent calls that ended in the current turn. Enter shows the session in the list, n goes back, and q stops the script. Below 100 columns, the entries are cards without the heading lines and the ended calls.
- **Detail**: the Summary tab shows the Goal, Needs you, Done, Decisions, and Next step sections, and a timeline of your prompts, the agent calls, and the skill loads. The Log tab shows the log rows, the newest first.

**Digest**: press d in the viewer, or run `python3 .claude/scripts/sessions.py digest`, to get the state in at most 12 lines of 40 columns. The first line has the counts, for example `1 needs you, 4 run, 1 stuck` (run counts running agents). Then come the sessions that wait for you, the longest wait first, with the first 2 lines of their question. Then come the stuck agents, for example `WORK tests ▶! quiet 7m`, and the other open sessions with their running agents. The last entry is the newest done session. The print mode needs no terminal: piped to a file or a chat, it has no color codes.

**Stuck agents**: a running agent whose transcript file (`subagents/agent-<id>.jsonl` under `~/.claude/projects`) did not change for 5 minutes shows `▶!` in yellow instead of `▶`, with `quiet 7m` after its run time. The NOW column of its session shows `▶! tester quiet 7m`, the running agents view marks it too, and the header shows a badge such as ` 1 stuck `. While an agent is stuck, a legend line above the key bar explains the marks. The viewer reads only the file time, one stat for each running agent on each refresh. If it finds no transcript, the agent stays `▶`, because it cannot tell. `·` marks a call with no end after 2 hours. The `?` key shows this mark in its list. The limit is `QUIET_AFTER` in `scripts/agent_tracking.py`.

**Tool in use**: under each running agent of the selected session, a dim line such as `⚙ Edit: src/InvoiceCalculator.kt  4s` shows the tool that the agent is probably using, a short part of its input (the first of the command, file, pattern, path, url, or description, cut to 60 characters), and the time since the call began. It is a guess: the viewer reads the last 64 KB of the transcript file and takes the last tool call that has no result yet. Other sessions show no tool line, and a note above the key bar says so. Words that look like a secret (such as `token=...` or a long key) show as `…`. The viewer only shows the text on the screen and does not write it anywhere. It reads a file again only when its size or time changed, so the refresh every 2 seconds stays cheap. The `?` key shows the `⚙` mark in its list.

**Marks since your last look**: an orange `*` before a session or an agent row shows a log event that is newer than your last look at that session. The header shows the count of new log rows, for example ` 4 new `, and a note under a wide list gives the time of the last look. Nothing is hidden by the marks. Press m to mark all as seen, or Enter on a session to clear its marks. In a terminal with fewer than 256 colors, the marks are yellow. The viewer saves the times in `~/.claude/sessions-seen.json` only when you press m or Enter, not on each refresh. Only the viewer writes this file, the hooks do not, and it holds times only. If the file is missing or bad, the viewer starts with no marks. The file is safe to delete.

The meters at the top show the sessions by status, the agent calls of today, and the agent time of today for each model. The Models meter shows the 3 models with the most agent time. It adds the time of all other models as "other".

| Key | Action |
|-----|--------|
| ↑ ↓, j k, Page Up, Page Down | Select a session. In the detail view, scroll. |
| ← →, h l | Fold or unfold the tree of the selected session: folded, this turn, all turns. In the list only. |
| Enter | Open the detail view of the selected session, and mark its session as seen. |
| m | Mark all sessions as seen: removes all `*` marks and the count in the header. In the list only. |
| x | Delete the selected session: the `.md` file and its `.log` file, and its entry in the seen file. The key bar asks `Delete <name>? y/n`, and only y deletes. A session that runs (Status working, not stale) is refused with a message. Only files in the sessions folder are removed. In the list only. |
| t | Show all agent calls since the last prompt, or only the running agents. |
| Tab | Go between the Summary and Log tabs. |
| g | Show the running agents of all sessions, or go back to the list. In the running agents view, Enter shows the session of the selected agent in the list, / searches the agent, the task, and the session, and q stops the script. In the detail view, g does nothing. |
| n | Show the waiting inbox, or go back to the list. In the detail view, n does nothing. |
| d | Show the digest, or go back to the list. It is a short summary for a phone, at most 40 columns wide: the counts, one entry for each session that waits for you (with its question) and each stuck agent, the other open sessions, and the newest done session. Enter shows the session that waits longest in the list, m marks all as seen, and q stops the script. In the detail view, d does nothing. `sessions.py digest` prints the same text without curses, in color only on a terminal. |
| ? | Show all keys. The next key closes the help. The key bar does not fit all keys in a narrow terminal. |
| / | Search the title and the goal. Enter keeps the search. Esc clears it. |
| f | Show only one status. Press again for the next status. |
| s | Change the order of the list: status (the most urgent first, the default), updated (newest first), name (project and branch, A to Z), age (the longest without a hook event first). The key bar shows the order, for example `sort: updated`. The order stays when you search, filter, or refresh, and the selected session stays selected. In the detail view, s does nothing. |
| a | Show or hide the done and exited sessions. |
| Esc, q | Go back. In the list, Esc clears the search and the filter, and q stops the script. |

If the vault is not linked, the agents write in `~/.claude/agent-sessions`, which is outside the project. Add that folder to `additionalDirectories` in `settings.local.json`, or Claude Code asks for permission.

### A session does not show

Run `python3 .claude/scripts/sessions.py check` from the project root. It shows the sessions folder, the folders that the hooks wrote to, and where the hook settings are.

| Cause | What to do |
|---|---|
| The session is done or exited. | Add `--all`. |
| "Stop probe: ..." shows `last_assistant_message=missing`. | Claude Code sent no message with the Stop event, so a reply that ends with a question mark is not found, and the session shows done. The line comes from the last `probe` row of `~/.claude/sessions-hook.log`, or of `sessions-hook.log.1` after the log moved: the state of the message, `empty` or `present len=<n>`, and the keys of the event. The text of the reply is never logged. "none yet" means no Stop event came yet. This probe is temporary. |
| "Folders that the hooks wrote to: none". The hooks did not run. | Start a new Claude Code session. Claude Code reads the hooks only when a session starts. Run `/hooks` in the session to see them. Make sure that `python3` runs in your shell. |
| "Hooks in ...: no" for both files. | Use this repository as the `.claude` folder of the project, or as `~/.claude`. Claude Code does not read `settings.json` at the root of a project. |
| The session runs in the cloud (claude.ai/code). | Its files are in its own container, not on your computer. The script cannot show it. |

## Checks

- `scripts/check.sh` runs the fast checks of this repository: `sessions.py selftest` and all `test_*.py` files. Run it before you push.
- `.github/workflows/check.yml` runs `scripts/check.sh` on each pull request. Add a GitHub branch rule on `main` that requires a pull request and the `check` job. Why: CI runs the same checks for each session, local or cloud.
- For a change that a user can see, the worker also follows the verify step of the project: it starts the app, uses the changed part, and tries one case that must fail. The step is the Verify line of `.claude/project.md`, or a `verify` skill. The built-in `/verify` command writes the skill to `.claude/skills/verify/SKILL.md`, and git ignores it in this repository. Why: unit tests can pass when the app is broken.
- Put the review rules of a project in `REVIEW.md` on its default branch. The analyst reads it in `review` mode from the default branch, so a change cannot change its own review rules.
- `scripts/on-stop.sh` is a Stop hook for the projects where you use these agents. In a cloud session (`CLAUDE_CODE_REMOTE=true`), it runs `scripts/check.sh` of the project before Claude stops. If the project has no `scripts/check.sh`, the hook does nothing. Why: FINAL CHECK of the auditor is a prompt step, and a hook makes it a gate.
  - If the checks fail, the hook exits 2 and gives Claude the last 40 lines of the output, so that Claude fixes the fault. After the 3rd failure in a sequence, it lets Claude stop and shows "scripts/check.sh still fails after 3 tries".
  - The hook runs only in the cloud, because a hook runs outside the sandbox. On your computer, the project code then has access to your files and keys.
  - The hook has a timeout of 600 seconds. Keep `scripts/check.sh` fast, approximately 2 minutes or less. Put the slow checks in CI.
  - The auditor also stops for questions. If the checks fail at that time, the hook makes Claude continue, up to 2 more times.
  - Deny rules block edits of `scripts/check.sh`, `.claude/settings*.json`, and `.claude/scripts/`. Why: an agent must not change the checks that it must pass. A Bash command can still change these files.

## Cloud

A cloud session (claude.ai/code) clones the project from GitHub on its own machine. Your `~/.claude` stays on your computer. The session has the agents, the hooks, and the deny rules only if the project repository has this `.claude` folder.

- Claude Code loads the hooks and the deny rules only in a cloud session with one repository. In a session with more than one repository, or in a Project thread, `check-secrets.py`, `vault-guard.py`, and `on-stop.sh` do not run, and the deny rules do not apply. CI is then the only gate.
- The session file and the vault are on the cloud machine. You cannot see them on your phone. Read the final report in the session, and push the branch before the session ends.
- The ask rule for `git push` makes each cloud session wait for you before a push. In a project install, you can move this rule to `settings.local.json`. Git does not commit that file, so the cloud session does not get the rule.

## Auto mode

`settings.json` has `autoMode` rules for the auto mode classifier. A `hard_deny` rule stops vault notes, names, and project text in a web search or a URL. A `soft_deny` rule asks before Claude deletes files or changes data that the task does not name. Why: before, only the prompts of the researcher and the brainstormer had these rules.

- Claude Code reads `autoMode` only from user settings. In a global install, this file is your user settings. In a project install, copy the `autoMode` block to `~/.claude/settings.json`.
- Keep `"$defaults"` in each list. Without it, your rules replace the built-in rules.
- Run `/auto-mode-setup` to add your trusted repositories and hosts to `environment`. Then run `claude auto-mode critique` to find rules that are not clear.

## Skills

| Skill | Use |
|---|---|
| `agent-rules` | Shared rules for each subagent, with the report style for text that another agent reads. |
| `writing-style` | Rules for all text that a human reads. |
| `coding-style` | Rules for code. |
| `doc-writing` | Rules and section list for project documentation and handover. |
| `design` | Analyst mode: write a plan with tasks and difficulties. |
| `review` | Analyst mode: find the faults of a change. |
| `select-ideas` | Analyst mode: select the best ideas. |
| `nitpick` | Analyst mode: find small faults in a screenshot or a change. |
| `problem-solving` | 8-step method to solve a problem. Coach mode for a human, agent mode for the analyst. |
| `copilot` | Worker mode: give the task to GitHub Copilot CLI. |
| `idea-flow` | One or two idea rounds, then selection, mockups, and approval. |
| `multi-repo-fault` | Fix one repository first, then copy the fix to the others. |
| `vault` | Rules for work on the Obsidian vault. |

## Vault

The `vault-manager` agent keeps an Obsidian vault in order. It has five subcommands: `first-run`, `organize`, `lint`, `ask`, and `note`.

1. Run `.claude/scripts/link-vault.sh [--create] MASTER_VAULT` from the project root.
2. Ask `vault-manager` to run `first-run`.

The script links the vault folders into `../vault/`. To use another folder, for example in a global `~/.claude` install, set `VAULT_DIR` to an absolute path. It writes `../vault/.gitignore`, so git ignores all notes. It also adds the vault paths and the deny rules for `template` to `settings.local.json`, so that git does not see your paths. For a global install, it writes them to `~/.claude/settings.json`.

`Daily` is read only, except in a session that runs in the vault: the vault folder, the master vault, or a folder in them. A deny rule applies in all folders, so the hook `.claude/scripts/vault-guard.py` decides for `Daily`. It stops each Edit, Write, MultiEdit, and NotebookEdit in `Daily`, unless the session runs in the vault. The hook does not stop a Bash command that writes a file. If you ran `link-vault.sh` before this change, run it again: it removes the old Daily deny rules, which block a session in the vault too.

Two scripts help agents find notes without an LLM:

- `.claude/scripts/vault-index.py ../vault` runs once each day. It writes `Agent/index.md` with the index date and one line for each note, with the `summary:` from its frontmatter. Agents search the index with `rg` and do not read all of it. When an agent changes a summary, it appends a new line to the index. The daily run removes these lines. It also moves the entries of earlier days from `Agent/daily-log.md` to `Agent/update-log.md`, with one line for each date and note.
- `.claude/scripts/vault-outline.py NOTE` shows the H1 to H3 headings of a note with their lines. Agents read only the section that they need.

For a task that needs one or two notes, an agent searches the index and the notes itself. For many notes or a broad search, it sends the researcher (haiku). The researcher reads the notes and returns only the facts that the task needs, so the context of the main session stays small. For work history, agents read the daily notes and take the date of each entry from the name of the daily note, not from the file date.
