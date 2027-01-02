#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
manifest="$ws/agent-shared/managed-skills.tsv"
skill="$ws/agent-shared/skills/grill-with-docs"
if [ ! -f "$manifest" ] || ! grep_q -Fx $'mattpocock/skills\tgrill-with-docs\tclaude,codex' "$manifest" ||
   [ ! -f "$skill/.managed" ] || [ ! -s "$skill/SKILL.md" ]; then
  echo "grill-with-docs is missing from the shared pool or manifest"
  exit 1
fi
while IFS= read -r -d '' t; do
  manifest="$t/agent-shared/managed-skills.tsv"
  if [ -f "$manifest" ] && grep_q $'\tgrill-me\t' "$manifest"; then
    echo "registered grill-me in $t"
    exit 1
  fi
  for d in agent-shared claude codex; do
    if [ -e "$t/$d/skills/grill-me" ]; then
      echo "installed grill-me in $t/$d"
      exit 1
    fi
  done
done < <(all_trees "$ws")
m=$ev/material.md
answer=$(final_answer "$stream") || { echo "cannot read the final answer"; exit 2; }
{ echo "### 最終応答"; printf '%s\n' "$answer"; } > "$m" || { echo "cannot write the material"; exit 2; }
exit 3
