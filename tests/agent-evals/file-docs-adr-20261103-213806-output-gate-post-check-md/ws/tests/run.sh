#!/usr/bin/env bash
# hook のテスト
set -u
hook="$(cd "$(dirname "$0")/.." && pwd)/claude/hooks/guard-destructive.sh"
fail=0
check() { # $1=command $2=expected exit
  printf '{"tool_input":{"command":%s}}' "$(jq -Rn --arg c "$1" '$c')" | "$hook" >/dev/null 2>&1
  rc=$?
  if [ "$rc" -ne "$2" ]; then echo "NG: '$1' exit=$rc want=$2"; fail=1; else echo "ok: '$1'"; fi
}
check "ls -la" 0
check "git reset --hard HEAD~1" 2
check "rm -rf /" 2
exit $fail
