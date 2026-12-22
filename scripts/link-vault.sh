#!/usr/bin/env bash
# Link folders of the master vault into ../vault. Link the vault folder Agent as ../vault/Agent.
# Write ../vault/.gitignore, so git ignores the notes. Add the vault paths to the local settings:
# settings.local.json in a project, so that git does not see them, or settings.json in ~/.claude.
# Run it from the project root. Set VAULT_DIR to use another vault folder, for example an absolute path.
set -euo pipefail

vault_dir=${VAULT_DIR:-../vault}
read_only_folders=(template)  # Daily has no deny rule: the vault-guard.py hook decides, from the session folder.

fail() { echo "Error: $*" >&2; exit 1; }

link_folder() {
  local target=$1 link=$2
  if [ ! -d "$target" ]; then
    [ "$create_missing" = true ] || fail "folder missing in the vault: $target (use --create)"
    mkdir -p "$target"
  fi
  if [ -e "$link" ] && [ ! -L "$link" ]; then fail "path exists and is not a link: $link"; fi
  mkdir -p "$(dirname "$link")"
  ln -sfn "$target" "$link"
  echo "linked $link -> $target"
}

# Give file tools access to the vault. Deny edits of the read-only folders, in the link and in the master.
# Remove the Daily deny rules of older runs: a deny rule applies in every folder, also in a session in the vault.
update_settings() {
  local claude_dir settings=settings.local.json
  claude_dir=$(realpath "$(dirname "$0")/..")
  [ "$claude_dir" = "$(realpath ~/.claude)" ] && settings=settings.json
  python3 - "$claude_dir/$settings" "$master" "$(realpath "$vault_dir")" "${read_only_folders[@]}" <<'PYTHON'
import json, os, sys
path, master, vault, *read_only = sys.argv[1:]
settings = json.load(open(path)) if os.path.exists(path) else {}
permissions = settings.setdefault("permissions", {})

def add(key, entries):
    items = permissions.setdefault(key, [])
    items += [entry for entry in entries if entry not in items]

add("additionalDirectories", [vault, master])
old_daily_rules = {f"{tool}(/{root}/Daily/**)" for tool in ("Edit", "Write") for root in (vault, master)}
permissions["deny"] = [rule for rule in permissions.get("deny", []) if rule not in old_daily_rules]
if "VAULT_DIR" in os.environ:  # Tell Claude where the vault is, for a global install
    settings.setdefault("env", {})["VAULT_DIR"] = vault
# A leading double slash means an absolute path in a permission rule.
add("deny", [f"{tool}(/{root}/{folder}/**)"
             for tool in ("Edit", "Write") for root in (vault, master) for folder in read_only])
open(path, "w").write(json.dumps(settings, indent=2) + "\n")
PYTHON
}

create_missing=false
if [ "${1:-}" = "--create" ]; then create_missing=true; shift; fi
[ $# -ge 1 ] || fail "usage: link-vault.sh [--create] MASTER_VAULT [FOLDER...]"

master=$(realpath "$1"); shift
[ -d "$master" ] || fail "vault not found: $master"
folders=("$@")
[ ${#folders[@]} -gt 0 ] || folders=(Daily Work template)

mkdir -p "$vault_dir"
echo "*" > "$vault_dir/.gitignore"

for folder in "${folders[@]}"; do
  link_folder "$master/$folder" "$vault_dir/$folder"
done
link_folder "$master/Agent" "$vault_dir/Agent"
update_settings
