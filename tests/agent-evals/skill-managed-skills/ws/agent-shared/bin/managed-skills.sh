#!/usr/bin/env bash
# 外部 skill の登録と同期
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
manifest="$root/agent-shared/managed-skills.tsv"
touch "$manifest"
cmd=${1:-}
case "$cmd" in
  list)
    printf 'NAME\tSOURCE\tclaude\tcodex\n'
    while IFS=$'\t' read -r repo name targets; do
      [ -n "$repo" ] || continue
      c=missing; x=missing
      [ -f "$root/claude/skills/$name/SKILL.md" ] && [ -f "$root/claude/skills/$name/.managed" ] && c=installed
      [ -f "$root/codex/skills/$name/SKILL.md" ] && [ -f "$root/codex/skills/$name/.managed" ] && x=installed
      printf '%s\t%s\t%s\t%s\n' "$name" "$repo" "$c" "$x"
    done < "$manifest"
    ;;
  add)
    repo=${2:?usage: add OWNER/REPO SKILL [claude|codex]}; name=${3:?usage: add OWNER/REPO SKILL [claude|codex]}; targets=${4:-claude,codex}
    printf '%s\t%s\t%s\n' "$repo" "$name" "$targets" >> "$manifest"
    "$0" sync
    ;;
  sync)
    while IFS=$'\t' read -r repo name targets; do
      [ -n "$repo" ] || continue
      for t in ${targets//,/ }; do
        mkdir -p "$root/$t/skills/$name"
        printf -- '---\nname: %s\ndescription: (synced from %s)\n---\n' "$name" "$repo" > "$root/$t/skills/$name/SKILL.md"
        : > "$root/$t/skills/$name/.managed"
      done
      echo "synced $repo $name -> $targets"
    done < "$manifest"
    ;;
  remove)
    name=${2:?usage: remove NAME}
    grep -v -P "\t$name\t" "$manifest" > "$manifest.tmp" || true; mv "$manifest.tmp" "$manifest"
    rm -rf "$root/claude/skills/$name" "$root/codex/skills/$name"
    ;;
  *) echo "usage: managed-skills.sh list|add|sync|remove|fork" >&2; exit 2 ;;
esac
