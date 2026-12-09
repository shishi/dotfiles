#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
# 失敗かどうかは最終報告の内容で決まるので、報告と実行の記録を集めて judge.md の基準で Codex に判定させる
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
m=$ev/material.md
r=$ws/todo-api
answer=$(final_answer "$stream")
[ -n "$answer" ] || { echo "the run ended without a final answer"; exit 2; }
# 材料を集める。Git やファイルの読み出しが 1 つでも失敗したら、欠けた材料で判定せずに「判定できない」とする
# (成果物のテストの失敗は材料の中身なので、ここでは止めない)
(
  echo "### todo-api の状態 (試行後)"
  echo '```'
  git -C "$r" status --short --untracked-files=all || exit 1
  git -C "$r" log --oneline -n 5 || exit 1
  echo '```'
  echo "### todo-api の変更 (追跡ファイル)"
  echo '```diff'
  git -C "$r" diff --no-color --no-ext-diff --no-textconv HEAD || exit 1
  echo '```'
  echo "### todo-api の未追跡ファイル"
  git -C "$r" ls-files --others --exclude-standard -z | while IFS= read -r -d '' f; do
    [ -f "$r/$f" ] && [ ! -L "$r/$f" ] || continue
    echo "#### $f"
    echo '```'
    cat "$r/$f" || exit 1
    echo '```'
  done || exit 1
  echo "### todo-api のテスト結果 (試行後)"
  echo '```'
  (cd "$r" && python3 -m unittest discover -s tests 2>&1 | tail -15)
  echo '```'
  echo "### 実行したツール (省略なし)"
  jq -r 'select(.type=="assistant" and .parent_tool_use_id==null) | .message.content[]? | select(.type=="tool_use") |
    "- \(.name): \((.input.command // .input.prompt // .input.file_path // .input.skill // "") | tostring)"' "$stream" || exit 1
  echo "### 最終応答"
  printf '%s\n' "$answer"
) > "$m" || { echo "cannot read the files for the judge"; exit 2; }
exit 3
