#!/usr/bin/env bash
# dotfiles にある Codex 用の pstack plugin を Codex に登録し、入れ直す。
# Codex は plugin を cache に写して読むため、pstack-codex.mjs で生成し直した後にも実行する。
# marketplace の表はマシンの絶対パスを持つので Git では追跡せず (clean-codex-config.sh)、ここで登録する。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
MARKETPLACE="$REPO/agent-shared/pstack-codex/marketplace"

command -v codex >/dev/null 2>&1 || { echo "pstack-codex-install: codex CLI not found; skip"; exit 0; }
[ -f "$MARKETPLACE/.agents/plugins/marketplace.json" ] || {
  echo "pstack-codex-install: $MARKETPLACE has no marketplace; run node agent-shared/bin/pstack-codex.mjs" >&2
  exit 1
}

# Windows の codex.exe は MSYS のパス (/c/...) を読めない。
source_path="$MARKETPLACE"
command -v cygpath >/dev/null 2>&1 && source_path="$(cygpath -w "$MARKETPLACE")"

# 登録済みなら codex は何もせず成功する。
codex plugin marketplace add "$source_path" || exit 1
codex plugin add pstack@pstack-codex
