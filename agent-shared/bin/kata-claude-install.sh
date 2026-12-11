#!/usr/bin/env bash
# dotfiles にある Claude Code 用の kata plugin を登録し、入れ直す。
# kata の build.mjs で生成し直した後にも実行する。登録後に marketplace のパスを
# 相対表記へ寄せ、設定ファイルを可搬に保つ。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
MARKETPLACE="$REPO/agent-shared/kata/dist/claude"

command -v claude >/dev/null 2>&1 || { echo "kata-claude-install: claude CLI not found; skip"; exit 0; }
[ -f "$MARKETPLACE/.claude-plugin/marketplace.json" ] || {
  echo "kata-claude-install: $MARKETPLACE has no marketplace; run node agent-shared/kata/scripts/build.mjs" >&2
  exit 1
}

claude plugin marketplace add "$MARKETPLACE" || exit 1
claude plugin install kata@kata-local

if command -v python3 >/dev/null 2>&1; then
  python3 "$REPO/agent-shared/bin/relativize-claude-marketplaces.py" || \
    echo "kata-claude-install: marketplace path normalization failed" >&2
fi
