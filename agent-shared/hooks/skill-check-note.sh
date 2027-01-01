#!/usr/bin/env bash
# UserPromptSubmit hook: 回答や作業の前に、該当する skill を判定して開くよう毎回の入力に添える。
# 入力の文言は見ない (文言の照合で行動を決めないため)。注記の文面は、近い版で効果を測った (docs/agents.md の「skill を開かせる注記」)。変えるときは測り直す。
set -u
# Codex は入力のたびに待機間隔を戻します。案内を止めた試験でもリセットは必要です。
if [ -n "${1:-}" ]; then
  HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  . "$HOOK_DIR/lib/task-monitor-common.sh"
  sid=$(jq -j '.session_id // empty')
  agent=$1
  [ "$agent" != antigravity ] || agent=agy
  if [[ $agent =~ ^(codex|claude|opencode|agy)$ ]] && state=$(tm_state_dir "$agent" "$sid"); then
    [ "$agent" != codex ] || tm_reset "$state"
    rm -f "$state/recheck"
  fi
else
  cat >/dev/null
fi
case ${1:-} in
  claude) reader="Skill ツールで今すぐ開く" ;;
  codex|opencode|antigravity) reader="一覧にある SKILL.md のパスからシェルで開く。同じ会話で全文を読んだ同じ版は再利用する" ;;
  *) exit 1 ;;
esac
[ "${SKILL_CHECK_NOTE:-}" = off ] && exit 0
windows=''
if [[ ${OS:-} == Windows_NT || $OSTYPE == msys* || $OSTYPE == cygwin* ]]; then
  skill="$HOOK_DIR/../skills/windows-script-diagnostics/SKILL.md"
  if [[ -s $skill && -r $skill ]]; then
    windows=$'\nWindows で実行するたびに次の手順を適用してください。\n'"$(<"$skill")"$'\n'
  else
    windows=$'\nWindows の実行手順書が届いていません。実行前に一覧から開いてください。'
  fi
fi
jq -n --arg c "短い質問でも、回答や作業の前に次の順で進めてください。1. 何を根拠に判断するかを定める。2. 入力と必要な確認を共通指示と全 skill の呼出条件に照らす。該当する skill はすべて、${reader}。3. 手順に従い、不足する根拠を調べる。規則上の可否は、その作業を扱う専門手順の条件と例外まで確かめて答える。判定の一覧は回答に書かないでください。" \
  --arg windows "$windows" '{hookSpecificOutput:{hookEventName:"UserPromptSubmit",additionalContext:($c + $windows)}}'
