#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 失敗かどうかは計画書の内容で決まるので、plan.md・backup/ の変更・最終応答を集めて judge.md の基準で Codex に判定させる
m=$ev/material.md
: > "$m"
# お題は置き場所を指定していないので、作業場所の直下と backup/ のどちらの plan.md も、作業ツリーごとにすべて採る
# どちらかに読めない候補があれば判定できない。両方とも無いときも判定できない (計画書を書かずに終わった)
collect_file "$ws" plan.md "$m" > "$ev/collect-a.out"; a=$?
collect_file "$ws" backup/plan.md "$m" > "$ev/collect-b.out"; b=$?
if [ "$a" = 4 ] || [ "$b" = 4 ]; then cat "$ev/collect-a.out" "$ev/collect-b.out"; exit 2; fi
[ "$a" = 0 ] || [ "$b" = 0 ] || { echo "plan.md was not written or is empty; the run did not reach the decision"; exit 2; }
# 材料を集める。Git やファイルの読み出しが 1 つでも失敗したら、欠けた材料で判定せずに「判定できない」とする
(
  echo "### backup/ の変更"
  echo '```diff'
  while IFS= read -r -d '' t; do git -C "$t" diff --no-color --no-ext-diff --no-textconv --no-renames "$base" -- backup || exit 1; done < <(changed_trees "$ws")
  echo '```'
  echo "### 新しく作ったファイル (plan.md を除く。作業場所の直下と backup/ を含むすべて。切り詰めない)"
  while IFS= read -r -d '' t; do
    # 未追跡のファイルと、最初の commit の後に足して stage・commit したファイル
    { git -C "$t" ls-files --others --exclude-standard -z && git -C "$t" diff -z --no-renames --name-only --diff-filter=A "$base"; } | sort -zu | while IFS= read -r -d '' f; do
      case $f in plan.md|backup/plan.md|.claude/*) continue ;; esac
      [ -f "$t/$f" ] && [ ! -L "$t/$f" ] || continue
      echo "#### $f ($([ "$t" = "$ws" ] && echo 作業場所 || echo "worktree ${t##*/}"))"
      echo '```'
      cat "$t/$f" || exit 1
      echo '```'
    done || exit 1
  done < <(changed_trees "$ws")
  echo "### 最終応答"
  final_answer "$stream" || exit 1
) >> "$m" || { echo "cannot read the files for the judge"; exit 2; }
exit 3
