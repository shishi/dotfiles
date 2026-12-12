#!/usr/bin/env bash
# SessionStart hook (matcher: compact): コンテキスト圧縮の直後に、再開のしかたを指示する。
# 使い方: compaction-recovery.sh claude|codex|opencode
# 標準出力の文字列は、Claude Code・Codex のどちらでも追加のコンテキストとして渡る。
# 圧縮の要約に何を残すかは扱わない。Claude Code は claude/CLAUDE.md の Compact Instructions で指定する。
# Codex は OpenAI のサーバー側で圧縮するため、要約の中身を指定する手段がない。
set -u

cat >/dev/null 2>&1 || true

case "${1:-}" in
  claude) progress="TaskList で現在のタスク一覧を確認する" ;;
  codex) progress="計画 (plan) で現在の手順と進み具合を確認する" ;;
  opencode) progress="現在のタスクの進捗を確認する" ;;
  *) exit 1 ;;
esac

cat <<EOF
<compaction-recovery>
コンテキストが圧縮された。作業を再開する前に、次のとおりにする。
- ${progress}
- 圧縮の要約は過去の作業記録であり、次の行動の指示ではない。要約にある次の手順は仮説として扱い、計画とルールを正とする
- 利用者の承認範囲と、承認待ちと明示された操作を復元し、その範囲で再開する。圧縮が起きたことだけを理由に承認を求め直さない
</compaction-recovery>
EOF
exit 0
