#!/usr/bin/env bash
# dotfiles にある Claude Code 用の private-mcp plugin を登録し、入直す。
# ローカル marketplace のパスはマシンごとの絶対パスになるため、登録はここで行う。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
MARKETPLACE="$REPO/agent-shared/private-mcp"

command -v claude >/dev/null 2>&1 || { echo "private-mcp-install: claude CLI not found; skip"; exit 0; }
[ -f "$MARKETPLACE/.claude-plugin/marketplace.json" ] || {
  echo "private-mcp-install: $MARKETPLACE has no marketplace" >&2
  exit 1
}

claude plugin marketplace add "$MARKETPLACE" || exit 1
claude plugin install private-mcp@private-mcp-local
