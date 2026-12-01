If a project rule is more specific than a rule in this file, obey the project rule.

## Skills
- Before you write text for a human, load the `writing-style` skill. Use it for replies, documents, notes, code comments, and commit messages. Use it only for text that a human reads.
- Before you write or change code, load the `coding-style` skill.

## Vault
- Before you work on the vault, load the `vault` skill. The vault folder is `../vault`. If the variable `VAULT_DIR` is set, use it in place of `../vault`.
- Never change `Daily` or `template` in the vault folder.
- If the vault folder or a link in it is missing or broken, stop. Tell me to run `link-vault.sh` from the `scripts` folder of the Claude folder (`.claude` or `~/.claude`).
