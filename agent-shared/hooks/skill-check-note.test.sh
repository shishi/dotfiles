#!/usr/bin/env bash
# 入力にかかわらず、UserPromptSubmit の追加コンテキストとして同じ注記を返すことを確かめる。
set -eu

HOOK="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)/skill-check-note.sh"
PASS=0
FAIL=0
check() {
  if [ "$2" = "$3" ]; then PASS=$((PASS + 1)); echo "ok: $1"; else FAIL=$((FAIL + 1)); echo "NG: $1 ($2)"; fi
}

out=$(jq -n '{prompt:"15けんをならべて"}' | bash "$HOOK" claude)
check 'イベント名が UserPromptSubmit' "$(jq -r .hookSpecificOutput.hookEventName <<<"$out")" UserPromptSubmit
note=$(jq -r .hookSpecificOutput.additionalContext <<<"$out")
check '注記が skill を開くよう求める' "$(grep -c 'Skill ツールで今すぐ開く' <<<"$note")" 1
other=$(jq -n '{prompt:"おれをまってるんじゃない"}' | bash "$HOOK" claude | jq -r .hookSpecificOutput.additionalContext)
check '入力が違っても同じ注記' "$other" "$note"
empty=$(bash "$HOOK" claude < /dev/null | jq -r .hookSpecificOutput.additionalContext)
check '標準入力が空でも注記を返す' "$empty" "$note"

off=$(jq -n '{prompt:"x"}' | SKILL_CHECK_NOTE=off bash "$HOOK" claude)
check 'SKILL_CHECK_NOTE=off なら何も出さない' "$off" ""

for agent in opencode antigravity; do
  note=$(bash "$HOOK" "$agent" </dev/null | jq -r .hookSpecificOutput.additionalContext)
  check "$agent はシェルで手順書を開く" "$(grep -c 'SKILL.md.*シェル' <<<"$note")" 1
done

for agent in '' unknown-agent; do
  status=0
  out=$(bash "$HOOK" ${agent:+"$agent"} </dev/null) || status=$?
  check "未定義の製品 $agent で案内を出さない" "$out" ""
  check "未定義の製品 $agent で失敗する" "$status" 1
done

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export TASK_MONITOR_STATE_DIR="$work"
mkdir -p "$work/codex/test"
echo 2 > "$work/codex/test/round"
note=$(bash "$HOOK" codex <<<'{"session_id":"test"}' | jq -r .hookSpecificOutput.additionalContext)
check 'Codex はシェルで手順書を開く' "$(grep -c 'SKILL.md.*シェル' <<<"$note")" 1
check '入力時に待機間隔を戻す' "$(test ! -e "$work/codex/test/round" && echo ok)" ok

skill="$(dirname "$HOOK")/../skills/windows-script-diagnostics/SKILL.md"
for agent in claude codex opencode antigravity; do
  for prompt in '集計して' '続けて'; do
    out=$(jq -n --arg prompt "$prompt" '{prompt:$prompt}' | OS=Windows_NT bash "$HOOK" "$agent")
    if jq -e --rawfile skill "$skill" '.hookSpecificOutput.additionalContext | contains($skill)' <<<"$out" >/dev/null; then
      ok=yes
    else
      ok=no
    fi
    check "$agent が Windows で実行前に手順全文を受け取る ($prompt)" "$ok" yes
  done
done
if [[ $OSTYPE == linux* || $OSTYPE == darwin* ]]; then
  check '他の OS では Windows の本文を付けない' "$(OS= bash "$HOOK" codex </dev/null | jq --rawfile skill "$skill" '.hookSpecificOutput.additionalContext | contains($skill)')" false
fi

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
