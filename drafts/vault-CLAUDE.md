# Vault Agent Instructions

This project gives you access to a part of my Obsidian vault. Use these rules for all work on the vault.

## Layout

The folder `vault/` holds symbolic links to folders in my master vault. The folder `agent/` is your own writable space.

| Path | Content | Access |
|------|---------|--------|
| `vault/Daily` | Daily notes and work timer entries | Read only |
| `vault/Work/task` | One note for each task. Name: `{start-date} name`. Sections: Task, Progress, Details | Write only in Progress |
| `vault/Work/issues` | Memos about issues | Read only |
| `vault/Work/knowledge` | Knowledge base | Read only |
| `vault/Setup`, `vault/tool` | Setup memos and my tools | Read only. Planned to merge into knowledge |
| `agent/` | Indexes, reports, drafts, notes about the vault | Read and write |

If a rule and a request disagree, follow the rule and tell me.

## Start of each session

1. If `vault/` is missing or a link is broken, stop. Tell me which link is missing.
2. Read `agent/vault-guide.md` if it exists.
3. If `agent/vault-guide.md` is missing, run the first-run procedure below.

## Find notes

Do not read the whole vault. Use the index and search tools.

1. Read `agent/index.md`. It has one line for each note: path, title, one-sentence summary, last change date.
2. Search with `rg` for a keyword. Open only the notes that match.
3. To list tags, run `rg -oNh '(^|\s)#[A-Za-z][\w/-]+' vault | sort | uniq -c | sort -rn`. Do not store the tag list in a file.
4. Use only tags that already exist. If you need a new tag, ask me.

## Write task notes

- Keep the sections Task, Progress, and Details in each task note.
- When you add to Progress, add a wikilink to the daily note of that day. Example: `[[2026-06-17]]`.
- Link only to notes that exist. Check with `ls` or `rg` before you write a link.
- If a concept has no note, write the link and add it to `agent/forward-references.md`.
- Never change a daily note.

## Outdated notes

Many notes, for example tool notes, are old.

- Do not delete or change old notes.
- Flag a note as stale if its last change date is more than 12 months old.
- Write stale notes to `agent/stale-report.md` with a one-line reason.
- Propose merges of Setup and tool into knowledge in `agent/merge-proposals.md`. I move the notes myself.

## First-run procedure

You have not seen this vault. Learn it before you write.

1. List the folders. Count the notes in each folder.
2. Read 10 notes from each folder. Choose notes from different years.
3. Write `agent/vault-guide.md`. Include the note templates, the tag style, the link style, the daily note name format, and my writing style.
4. Run the organizer agent on `vault/`. Write `agent/index.md` and `agent/stale-report.md`.
5. Show me the result. Wait for my approval before you do other work.

## Agents

Save each agent as a file in `.claude/agents/`.

- **organizer**: reads notes, checks structure and writing style, builds the index, and updates `agent/vault-guide.md`.
- **linter**: finds broken links, unknown tags, duplicate notes, and orphan notes. Writes `agent/lint-report.md`. Run it each week.
- **task-logger**: adds a Progress entry and a daily note link to a task note.

## Rules

- Write only in the places that the table allows.
- Update `agent/vault-guide.md` when you learn something new about the vault.
- If you are not sure, ask me. Do not guess a tag, a link, or a path.
