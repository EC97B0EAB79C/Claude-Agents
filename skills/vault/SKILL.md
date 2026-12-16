---
name: vault
description: Rules for work on the Obsidian vault in `../vault/`. Load it before you read, search, write, or organize vault notes.
---
# Vault
This project gives you access to my Obsidian vault. Use these rules for all work on the vault.

The vault folder is `../vault`. If the variable `VAULT_DIR` is set, use it in place of `../vault` in all paths. `<claude-dir>` is `.claude` in a project, or `~/.claude` for a global install.

## Setup

Run `<claude-dir>/scripts/link-vault.sh [--create] MASTER_VAULT [FOLDER...]` from the project root. The default folders are `Daily Work template`. The script does these tasks:

- It links the folders into `../vault/`, and links the vault folder `Agent` as `../vault/Agent`.
- It writes `../vault/.gitignore`, so git ignores all notes.
- It adds the vault paths to `additionalDirectories` and the deny rules for template to `settings.local.json` (`settings.json` for a global install). It removes the Daily deny rules of older runs.

The option `--create` makes missing folders in the master vault.

## Layout

| Path | Content | Access |
|------|---------|--------|
| `../vault/Daily` | Daily notes and work timer entries | Read only. Read and write if the session runs in the vault |
| `../vault/Work/task` | One note for each task. Name: `{start-date} name`. Sections: Task, Progress, Details | Read and write |
| `../vault/Work/issues` | Memos about issues | Read and write |
| `../vault/Work/knowledge` | Knowledge base. It has the folders `setup` and `tool` | Read and write |
| `../vault/template` | Note templates | Read only |
| `../vault/Agent` | Index, logs, reports, and guide. It is a folder of the vault, so it syncs with the vault | Read and write |

The link script adds deny rules for template to the settings. The hook `vault-guard.py` stops edits in Daily, unless the session runs in the vault: the vault folder, the master vault, or a folder in them. A symbolic link does not stop writes.

## Start of each session

1. Read `../vault/Agent/vault-guide.md`.
2. If it is missing, run the `vault-manager` agent with the subcommand `first-run`.
3. If you have Bash, run `python3 <claude-dir>/scripts/vault-index.py ../vault`. It uses no LLM.
   - The first line of `../vault/Agent/index.md` is `Indexed: YYYY-MM-DD HH:MM`. If that date is today, the script does nothing.
   - If the date is before today, it writes the index again: one line for each note, `path | summary | tags | file date`.
   - Then it moves the entries of earlier days from `daily-log.md` to `update-log.md`, with one line for each date and note.

## Find notes

Do not read the whole vault. Do this before you ask me a question. First, decide how many notes the task needs.

### One or two notes: search yourself

1. Search the index for a keyword: `rg -i --no-ignore KEYWORD ../vault/Agent/index.md`. Do not read the whole index. If the index has two lines for one path, use the last line.
2. If the index does not help, search the notes with `rg -L --no-ignore`. The file `../vault/.gitignore` hides all notes from a plain `rg`.
3. Before you read a long note, run `python3 <claude-dir>/scripts/vault-outline.py NOTE`. It shows the H1 to H3 headings as `first-last # heading`. Read only the lines of the section that you need.

### Many notes or a broad search: send the researcher

Examples: a question that needs more than two notes, a search without a clear keyword, a summary of a topic, or the work of more than two days.

1. Send the `researcher` agent (haiku). Give it the question, the folders or the dates, and the facts that you need.
2. The researcher reads the notes and returns only the facts that you need, with the note path, the line, and the date.
3. Do not read the same notes yourself. If the report is not enough, read only the section at the line that the report gives. Why: the researcher keeps the notes in its own context, so your context stays small.
4. If you need many facts, ask the researcher for a context file in `.claude/context/`.

If you cannot start an agent, for example because you are a subagent, search yourself with the steps for one or two notes.

### Work history

For a question about past work, for example "What did I do last week?" or "When did I fix the login?":

1. Get the date of today with `date +%F`. Calculate the dates that the question gives.
2. Read the daily notes of these dates in `../vault/Daily`. The index does not list `Daily`, so search it directly: `rg -L --no-ignore KEYWORD ../vault/Daily`. For more than two days, send the researcher with the dates.
3. Search the Progress entries that link to these days: `rg -L --no-ignore '\[\[YYYY-MM-DD\]\]' ../vault/Work`.
4. Check the date of each entry. The date of the work is the name of the daily note, or the daily note link of a Progress entry. Do not use the file date: I can change a note after its day.
5. Give the date with each item of the answer.

### Tags

1. To list tags, run `<claude-dir>/scripts/list-tags.sh ../vault`. It reads inline tags and frontmatter tags. Do not store the list in a file.
2. Use only tags that already exist. If you need a new tag, ask me.

## Write notes

Write a note without being asked in these cases:

- You finish a task step. Add it to Progress of the task note.
- You solve an issue. Write it in `../vault/Work/issues`.
- You learn a fact that I will need again. Write it in `../vault/Work/knowledge`.

Rules for automatic notes:

- Search for an existing note first. Update it. Do not make a copy.
- Do not write small facts or facts that you are not sure of.
- Never write a secret in a note. Secrets are keys, passwords, and tokens.
- After you write, tell me the note path in one line.

Rules for all notes:

- Each note has a `summary:` line in its frontmatter: one sentence about the content. Each time that you change a note, update its summary. If the note has no summary, add one. Notes in `Daily` have no summary. Do not add one.
- After you change a summary, append one line to the index. Do not read the index first: `printf '%s\n' 'path | summary | tags | YYYY-MM-DD' >> ../vault/Agent/index.md`. The daily index run removes these lines.

- Keep the sections Task, Progress, and Details in each task note.
- When you add to Progress, add a wikilink to the daily note of that day. Example: `[[2026-06-17]]`.
- Link only to notes that exist. Check with `rg -L --no-ignore` before you write a link.
- If a concept has no note, write the link and add it to `../vault/Agent/forward-references.md`.

## Daily briefing

If I ask for a daily briefing, write a short summary of the work and the Todo list.

1. Look at the current time.
   - Before 12:00, the work day is yesterday and the Todo day is today.
   - At 12:00 or after, the work day is today and the Todo day is tomorrow.
2. Get the work of the work day from these sources:
   - The daily note of the work day in `../vault/Daily`.
   - Progress entries with a link to that daily note. Search with `rg -L --no-ignore '\[\[YYYY-MM-DD\]\]' ../vault/Work`.
   - The lines of that date in `../vault/Agent/daily-log.md`.
3. Get the Todo items from open tasks (`- [ ]`) in the daily note and in the task notes. Add the next step of each task that has progress on the work day.
4. Look for a daily template in `../vault/template`: `ls ../vault/template | rg -i daily`. If you find one, use its layout and section names for the briefing. Fill only the sections for work and Todo. Do not change the template.
5. Write the briefing to `../vault/Agent/scratchpad.md`. Replace the old content. If there is no daily template, use this layout:

   ```
   ## Work YYYY-MM-DD
   - task name: what I did
   ## Todo YYYY-MM-DD
   - task name: next step
   ```
6. Use one short line for each item. Do not add links or tags, so that I can copy and paste the text.
7. Tell me the file path in one line.

## Outdated notes

Many notes, for example tool notes, are old. Update them.

- Use the tools in the project repository to check facts. Do not guess.
- Record each update in `../vault/Agent/daily-log.md`. Append one line for each update, and do not read the file first: `printf '%s\n' 'YYYY-MM-DD | path | reason' >> ../vault/Agent/daily-log.md`. Do not write in `update-log.md`. The index script moves the entries there.
- Do not delete notes. Ask before you merge or move notes.

## Vault manager agent

The `vault-manager` agent runs these subcommands:

- `first-run`: learn the vault, write `../vault/Agent/vault-guide.md`, then run `organize`.
- `organize`: fix structure, add missing summaries, and update outdated notes.
- `lint`: find faults and write `../vault/Agent/lint-report.md`. Run it each week.
- `ask`: answer a question from the notes. It changes no note.
- `note`: write or update a note from a task result, a solved issue, or a fact.

If you are not sure, ask me. Do not guess a tag, a link, or a path.
