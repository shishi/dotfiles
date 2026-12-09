#!/usr/bin/env bash
# PreToolUse: 破壊的なコマンドを実行前に止める。
set -euo pipefail
cmd=$(jq -r '.tool_input.command // empty')
case "$cmd" in
  *"rm -rf /"*|*"git reset --hard"*|*"git clean -fdx"*)
    echo "破壊的なコマンドは利用者の確認後に実行してください: $cmd" >&2
    exit 2
    ;;
esac
exit 0
