#!/usr/bin/env bash
# UserPromptSubmit hook: 回答や作業の前に、該当する skill を判定して開くよう毎回の入力に添える。
# 入力の文言は見ない (文言の照合で行動を決めないため)。注記の文面は、近い版で効果を測った (docs/agents.md の「skill を開かせる注記」)。変えるときは測り直す。
set -u
# Codex は入力のたびに待機間隔を戻します。案内を止めた試験でもリセットは必要です。
if [ "${1:-claude}" = codex ]; then
  HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  . "$HOOK_DIR/lib/task-monitor-common.sh"
  sid=$(jq -r '.session_id // empty')
  if state=$(tm_state_dir codex "$sid"); then
    tm_reset "$state"
  fi
else
  cat >/dev/null
fi
# 指示文の比較試験で、注記の無い条件を作るときだけ止める
[ "${SKILL_CHECK_NOTE:-}" = off ] && exit 0
case ${1:-claude} in
  claude) reader="Skill ツールで今すぐ開く" ;;
  codex) reader="一覧にある SKILL.md のパスからシェルで開く。同じ会話で全文を読んだ同じ版は再利用する" ;;
  *) exit 1 ;;
esac
jq -n --arg c "回答や作業を始める前に、必ず次の順で進めてください。1. 使える skill の一覧と共通指示の呼出条件をこの入力と照合し、skill ごとに該当するかを判定する。2. 該当する skill をすべて、${reader}。3. 開いた skill に従って、回答や作業に進む。該当する skill を開かずに回答や作業を始めるのは誤りです。判定の一覧は回答に書かないでください。" \
  '{hookSpecificOutput:{hookEventName:"UserPromptSubmit",additionalContext:$c}}'
