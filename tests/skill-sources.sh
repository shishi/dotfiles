#!/usr/bin/env bash
set -eu

cd "$(dirname "${BASH_SOURCE[0]}")/.."
REPO="$(pwd -P)"
fail() { echo "NG: $*" >&2; exit 1; }

python3 agent-shared/bin/skill-sources.py >/dev/null
for source_file in {agent-shared,standalone}/skills/*.skill-source; do
  [[ -f "$source_file" ]] || continue
  skill_dir=${source_file%.skill-source}
  while IFS=$'\t' read -r target scope url || [[ -n "$target" ]]; do
    case "$target" in '' | \#*) continue ;; ./) target=SKILL.md ;; esac
    resolved_target="$(python3 -c 'import os,sys; print(os.path.realpath(sys.argv[1]))' "$skill_dir/$target")"
    [[ -f "$skill_dir/$target" ]] &&
      git ls-files --error-unmatch -- "${resolved_target#"$REPO"/}" >/dev/null 2>&1 ||
      fail "$source_file: missing tracked target $target"
  done <"$source_file"
done

assert_untracked() {
  if git ls-files --error-unmatch -- "$1" >/dev/null 2>&1; then
    fail "$1: managed or generated files must be untracked"
  fi
}

while IFS=$'\t' read -r name repo selector targets; do
  case "$name" in '' | \#*) continue ;; esac
  assert_untracked "agent-shared/skills/$name/"
done <agent-shared/managed-skills.tsv

for overlay in agent-shared/skill-overlays/*.md; do
  [[ -f "$overlay" ]] || continue
  name=$(basename "$overlay" .md)
  assert_untracked "agent-shared/skills/$name/SKILL.md"
done

echo "OK: skill sources"
