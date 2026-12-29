#!/usr/bin/env bash
# 空のホームで Neovim を起動し、設定がプラグインを導入して使えるようになるところから確かめる。
set -eu
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
# Windows では、終了直後の言語サーバーがログを掴んでいて消せないことがある。残っても次の実行には影響しない。
trap 'rm -rf "$tmp" 2>/dev/null || :' EXIT
command -v cygpath >/dev/null 2>&1 && tmp=$(cygpath -m "$tmp")
export XDG_CONFIG_HOME="$tmp/config" XDG_DATA_HOME="$tmp/data" XDG_STATE_HOME="$tmp/state" XDG_CACHE_HOME="$tmp/cache"
mkdir -p "$XDG_CONFIG_HOME"
cp -R nvim "$XDG_CONFIG_HOME/nvim"
npm install --silent --no-audit --no-fund --prefix "$tmp/node" prettier@3 >/dev/null
bin="$tmp/node/node_modules/.bin"
command -v cygpath >/dev/null 2>&1 && bin=$(cygpath -u "$bin")
export PATH="$bin:$PATH"

nvim --headless -c 'lua if not vim.wait(600000, function() return vim.fn.exists(":Format") == 2 end) then vim.cmd.cquit() end' -c 'qa!'

plugins="$XDG_DATA_HOME"
[ -d "$plugins/nvim-data" ] && plugins="$plugins/nvim-data" || plugins="$plugins/nvim"
plugins="$plugins/site/pack/deps/opt"
SKKELUA_RUNTIME="$plugins/skkelua.nvim" CMP_RUNTIME="$plugins/nvim-cmp" \
  nvim --headless -u NONE -n -i NONE -c 'luafile tests/nvim-cmp-skkelua.lua' -c 'qa!'
nvim --headless -c 'luafile tests/nvim-deno-migration.lua'
