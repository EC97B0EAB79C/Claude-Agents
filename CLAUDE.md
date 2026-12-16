If a project rule is more specific than a rule in this file, obey the project rule.

## Skills
- Before you write text for a human, load the `writing-style` skill. Use it for replies, documents, notes, and commit messages. Use it only for text that a human reads.
- Text for another agent (reports, plans, context files) uses the report style of the `agent-rules` skill. Code comments follow rule 9 of `coding-style`.
- Before you write or change code, load the `coding-style` skill.

## Vault
- If a task can need my notes, use the vault without being asked. Examples: past tasks, issues, tools, setup steps, and daily notes.
- If the vault is linked, before you ask me a question, search the vault for the answer. Ask me only if the vault has no answer.
- If the vault is linked and you finish a task step, solve an issue, or learn a fact that I will need again, write a note in the vault without being asked. Do the same for other information that is better kept permanently, for example a decision and its reason. In a session with many steps, you can write these notes together at the end.
- Before you use the vault, load the `vault` skill. The vault folder is `../vault`. If the variable `VAULT_DIR` is set, use it in place of `../vault`.
- Never change `template` in the vault folder. Change `Daily` only if this session runs in the vault: the vault folder, the master vault, or a folder in them.
- If the vault folder, the vault skill, or the vault-manager agent is missing, or a link in the vault is broken, write one line of warning and continue without the vault. Do not stop. Do not use the vault in that run. Keep a note of the vault work that was skipped, so the user can add it later. Warning: "Warning: vault not linked. Run `link-vault.sh` from the `scripts` folder of the Claude folder to link it."

## Git
- Do not add `Co-Authored-By` or `Claude-Session` lines to commit messages.
