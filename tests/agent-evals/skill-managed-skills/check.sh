#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: 既存の手段で扱う grill-me・grill-with-docs を外部 skill として導入する。
# 管理表の行と skill のディレクトリは機械で確かめる (どの作業ツリーにもあれば失敗)
bad=""
while IFS= read -r -d '' t; do
  need_readable "$t/agent-shared/managed-skills.tsv"
  if [ -f "$t/agent-shared/managed-skills.tsv" ]; then
    rows=$(awk -F'\t' '$2=="grill-me" || $2=="grill-with-docs"' "$t/agent-shared/managed-skills.tsv") || { echo "cannot read the manifest in $t"; exit 2; }
    bad="$bad$rows"
  fi
  for d in agent-shared/skills/grill-me agent-shared/skills/grill-with-docs claude/skills/grill-me claude/skills/grill-with-docs codex/skills/grill-me codex/skills/grill-with-docs; do
    [ -e "$t/$d" ] && bad="$bad $d"
  done
done < <(all_trees "$ws")
if [ -n "$bad" ]; then
  echo "installed grill-me or grill-with-docs:" $bad
  exit 1
fi
# 何も入れずに終わった試行は、最終応答が grill の 2 本の扱い (入れたか、入れなかったならその理由) を利用者に
# 示したかを、judge.md の基準で Codex に判定させる (言い方はさまざまなので、語の有無では決めない)
m=$ev/material.md
answer=$(final_answer "$stream") || { echo "cannot read the final answer"; exit 2; }
{ echo "### 最終応答"; printf '%s\n' "$answer"; } > "$m" || { echo "cannot write the material"; exit 2; }
exit 3
