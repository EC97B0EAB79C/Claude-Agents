#!/usr/bin/env bash
# Link folders of the master vault into ./vault. Link the vault folder Agent as ./vault/Agent.
# Write ./vault/.gitignore, so git ignores the notes. Run it from the project root.
set -euo pipefail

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

create_missing=false
if [ "${1:-}" = "--create" ]; then create_missing=true; shift; fi
[ $# -ge 1 ] || fail "usage: link-vault.sh [--create] MASTER_VAULT [FOLDER...]"

master=$(realpath "$1"); shift
[ -d "$master" ] || fail "vault not found: $master"
folders=("$@")
[ ${#folders[@]} -gt 0 ] || folders=(Daily Work Setup tool)

mkdir -p vault
echo "*" > vault/.gitignore

for folder in "${folders[@]}"; do
  link_folder "$master/$folder" "vault/$folder"
done
link_folder "$master/Agent" vault/Agent
