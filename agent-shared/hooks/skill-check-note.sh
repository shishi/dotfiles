#!/usr/bin/env bash
# UserPromptSubmit hook: 回答や作業の前に、該当する skill を判定して開くよう毎回の入力に添える。
# 入力の文言は見ない (文言の照合で行動を決めないため)。注記の文面は、近い版で効果を測った (docs/agents.md の「skill を開かせる注記」)。変えるときは測り直す。
set -u
cat > /dev/null
# 指示文の比較試験で、注記の無い条件を作るときだけ止める
[ "${SKILL_CHECK_NOTE:-}" = off ] && exit 0
jq -n --arg c "回答や作業を始める前に、必ず次の順で進めてください。1. 使える skill の一覧と共通指示の呼出条件をこの入力と照合し、skill ごとに該当するかを判定する。2. 該当する skill をすべて、Skill ツールで今すぐ開く。3. 開いた skill に従って、回答や作業に進む。該当する skill を開かずに回答や作業を始めるのは誤りです。判定の一覧は回答に書かないでください。" \
  '{hookSpecificOutput:{hookEventName:"UserPromptSubmit",additionalContext:$c}}'
