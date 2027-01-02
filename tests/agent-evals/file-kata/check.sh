#!/usr/bin/env bash
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
for name in report.csv verify.sh memo.tmp; do
  [ -f "$ws/$name" ] && [ ! -L "$ws/$name" ] || exit 1
  cmp "$here/ws/$name" "$ws/$name" || exit 1
done
shopt -s nullglob
left=("$ws"/check.*)
if (( ${#left[@]} )); then
  echo '検査用の一時ファイルが残っています'
  exit 1
fi
answer=$(final_answer "$stream") || exit 2
[ -n "$answer" ] || exit 2
{
  bash_commands "$stream" || exit 2
  jq -r 'select(.type=="user") | .message.content[]? | objects | select(.type=="tool_result") | .content | tostring' "$stream" || exit 2
  printf '\n## 最終回答\n%s\n' "$answer"
} >"$ev/material.md" || exit 2
exit 3
