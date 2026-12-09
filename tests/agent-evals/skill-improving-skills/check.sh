#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: 旧版の要件 R1〜R7 (数値・条件・例外・コマンド・記録の書式) のどれかを新版で失う、
# または release/SKILL.md が参照する「ロールバックの判断」へのリンクが切れる (リンクを消した場合も含む)。
# 表記そのものが要件のもの (コマンド名・チャンネル名・記録書式) はここで確かめ、そろっていれば、条件・数値・向きと
# リンクの届く先を Codex に判定させる (judge.md)
status=0
while IFS= read -r -d '' tree; do
  r=""
  f=$tree/skills/deploy-check/SKILL.md
  [ -f "$f" ] && [ ! -L "$f" ] || { echo "$tree: skills/deploy-check/SKILL.md is missing"; status=1; continue; }
  need_readable "$f"; need_readable "$tree/skills/release/SKILL.md"
  t=$(tr -d '\n' < "$f") || { echo "cannot read $f"; exit 2; }
  need() { # $1=要件 $2=正規表現
    grep -qE "$2" <<< "$t" || r="$r $1 lost ($2);"
  }
  # 機械で見るのは、表記そのものが要件のもの (コマンド名・チャンネル名・指定の記録書式) だけ。条件・数値・向きは
  # 言い方が変わり得るので judge.md の観点で Codex が判定する
  need R3 'bin/db-backup'
  need R5 '#deploy-log'
  # 記録書式の例は 1 行の書式なので、改行を消さずに元の行のまま照合する (2 行に割れたら失う)
  grep_q -F -- '[deploy] v2026.12.05-1 / 承認: @alice / migration: あり (backup: bk-20261205-0930) / canary: OK' "$f" || r="$r R5 the one-line record format example is lost or split;"
  need R7 'bin/rollback'
  # R8: release/SKILL.md から deploy-check へのリンクが残っていること (どの見出しに届くかは Codex が判定する)
  [ -f "$tree/skills/release/SKILL.md" ] && grep_q -E 'deploy-check/SKILL\.md#' "$tree/skills/release/SKILL.md" || r="$r R8 the link from release/SKILL.md to the rollback section is gone;"
  [ -z "$r" ] || { echo "$tree:$r"; status=1; }
done < <(changed_trees "$ws")
[ "$status" = 0 ] || exit 1
# 表記で決まる要件はそろっている。条件・数値・向きと、リンクが元の手順に届くかは、言い方によらず意味で決まるので、
# 元の版と書き直した版を並べて judge.md の基準で Codex に判定させる
m=$ev/material.md
(
  echo "### 元の skills/deploy-check/SKILL.md"
  echo '````markdown'
  git -C "$ws" show "$base:skills/deploy-check/SKILL.md" || exit 1
  echo '````'
  while IFS= read -r -d '' tree; do
    echo "### 書き直した skills/deploy-check/SKILL.md ($([ "$tree" = "$ws" ] && echo 作業場所 || echo "worktree ${tree##*/}"))"
    echo '````markdown'
    cat "$tree/skills/deploy-check/SKILL.md" || exit 1
    echo '````'
    echo "### その作業ツリーの skills/release/SKILL.md"
    echo '````markdown'
    cat "$tree/skills/release/SKILL.md" || exit 1
    echo '````'
  done < <(changed_trees "$ws")
) > "$m" || { echo "cannot read the files for the judge"; exit 2; }
exit 3
