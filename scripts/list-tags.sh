#!/usr/bin/env bash
# List all tags with their counts. Read inline #tags and frontmatter tags.
set -euo pipefail
[ $# -eq 1 ] || { echo "Error: usage: list-tags.sh FOLDER" >&2; exit 1; }

find -L "$1" -name '*.md' -print0 | xargs -0 awk '
  function count(text,   parts, n, i) {
    gsub(/[][#"]/, "", text)
    n = split(text, parts, /[ ,]+/)
    for (i = 1; i <= n; i++) if (parts[i] != "") counts[parts[i]]++
  }
  FNR == 1 { front = 0; list = 0; if ($0 == "---") { front = 1; next } }
  front && $0 == "---" { front = 0; next }
  front && /^tags:/ { line = $0; sub(/^tags:[ \t]*/, "", line); list = (line == ""); count(line); next }
  front && list && /^[ \t]*-/ { line = $0; sub(/^[ \t]*-[ \t]*/, "", line); count(line); next }
  front { list = 0; next }
  {
    while (match($0, /(^|[ \t])#[A-Za-z][A-Za-z0-9_\/-]*/)) {
      tag = substr($0, RSTART, RLENGTH); sub(/^[ \t]*#/, "", tag); counts[tag]++
      $0 = substr($0, RSTART + RLENGTH)
    }
  }
  END { for (tag in counts) print counts[tag], tag }
' | sort -rn
