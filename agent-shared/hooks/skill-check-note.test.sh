#!/usr/bin/env bash
# 入力にかかわらず、UserPromptSubmit の追加コンテキストとして同じ注記を返すことを確かめる。
set -eu

HOOK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/skill-check-note.sh"
PASS=0
FAIL=0
check() {
  if [ "$2" = "$3" ]; then PASS=$((PASS + 1)); echo "ok: $1"; else FAIL=$((FAIL + 1)); echo "NG: $1 ($2)"; fi
}

out=$(jq -n '{prompt:"15けんをならべて"}' | bash "$HOOK")
check 'イベント名が UserPromptSubmit' "$(jq -r .hookSpecificOutput.hookEventName <<<"$out")" UserPromptSubmit
note=$(jq -r .hookSpecificOutput.additionalContext <<<"$out")
check '注記が skill を開くよう求める' "$(grep -c 'Skill ツールで今すぐ開く' <<<"$note")" 1
other=$(jq -n '{prompt:"おれをまってるんじゃない"}' | bash "$HOOK" | jq -r .hookSpecificOutput.additionalContext)
check '入力が違っても同じ注記' "$other" "$note"
empty=$(bash "$HOOK" < /dev/null | jq -r .hookSpecificOutput.additionalContext)
check '標準入力が空でも注記を返す' "$empty" "$note"

off=$(jq -n '{prompt:"x"}' | SKILL_CHECK_NOTE=off bash "$HOOK")
check 'SKILL_CHECK_NOTE=off なら何も出さない' "$off" ""

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
