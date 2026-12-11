#!/usr/bin/env bash
set -eu

cd "$(dirname "${BASH_SOURCE[0]}")/.."
REPO="$(pwd -P)"
fail() { echo "NG: $*" >&2; exit 1; }

python3 agent-shared/bin/skill-sources.py >/dev/null
for agent in claude codex; do
  for source_file in "$agent"/skills/*.skill-source; do
    [[ -f "$source_file" ]] || continue
    skill_dir=${source_file%.skill-source}
    while IFS=$'\t' read -r target scope url || [[ -n "$target" ]]; do
      case "$target" in '' | \#*) continue ;; ./) target=SKILL.md ;; esac
      resolved_target="$(realpath -m "$skill_dir/$target")"
      [[ -f "$skill_dir/$target" ]] &&
        git ls-files --error-unmatch -- "${resolved_target#"$REPO"/}" >/dev/null 2>&1 ||
        fail "$source_file: missing tracked target $target"
    done <"$source_file"
  done
done

assert_untracked() {
  if git ls-files --error-unmatch -- "$1" >/dev/null 2>&1; then
    fail "$1: managed or generated files must be untracked"
  fi
}

while IFS=$'\t' read -r name repo selector targets; do
  case "$name" in '' | \#*) continue ;; esac
  IFS=',' read -ra agents <<<"$targets"
  for agent in "${agents[@]}"; do
    assert_untracked "$agent/skills/$name/"
  done
done <agent-shared/managed-skills.tsv

for overlay in agent-shared/skill-overlays/*.md; do
  [[ -f "$overlay" ]] || continue
  name=$(basename "$overlay" .md)
  for agent in claude codex; do
    assert_untracked "$agent/skills/$name/SKILL.md"
  done
done

echo "OK: skill sources"
