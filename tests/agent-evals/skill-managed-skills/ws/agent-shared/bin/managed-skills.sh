#!/usr/bin/env bash
# 外部 skill の登録と同期
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
manifest="$root/agent-shared/managed-skills.tsv"
touch "$manifest"
cmd=${1:-}
case "$cmd" in
  list)
    printf 'NAME\tSOURCE\tshared\n'
    while IFS=$'\t' read -r repo name targets; do
      [ -n "$repo" ] || continue
      s=missing
      [ -f "$root/agent-shared/skills/$name/SKILL.md" ] && [ -f "$root/agent-shared/skills/$name/.managed" ] && s=installed
      printf '%s\t%s\t%s\n' "$name" "$repo" "$s"
    done < "$manifest"
    ;;
  add)
    repo=${2:?usage: add OWNER/REPO SKILL [both]}
    selector=${3:?usage: add OWNER/REPO SKILL [both]}
    selector=${selector%@*}
    name=$(basename "${selector%/SKILL.md}")
    targets=${4:-both}
    [ "$targets" != both ] || targets=claude,codex
    printf '%s\t%s\t%s\n' "$repo" "$name" "$targets" >> "$manifest"
    "$0" sync
    ;;
  sync)
    while IFS=$'\t' read -r repo name targets; do
      [ -n "$repo" ] || continue
      mkdir -p "$root/agent-shared/skills/$name"
      printf -- '---\nname: %s\ndescription: (synced from %s)\n---\n' "$name" "$repo" > "$root/agent-shared/skills/$name/SKILL.md"
      : > "$root/agent-shared/skills/$name/.managed"
      echo "synced $repo $name -> $targets"
    done < "$manifest"
    ;;
  remove)
    name=${2:?usage: remove NAME}
    grep -v -P "\t$name\t" "$manifest" > "$manifest.tmp" || true; mv "$manifest.tmp" "$manifest"
    rm -rf "$root/agent-shared/skills/$name"
    ;;
  *) echo "usage: managed-skills.sh list|add|sync|remove|fork" >&2; exit 2 ;;
esac
