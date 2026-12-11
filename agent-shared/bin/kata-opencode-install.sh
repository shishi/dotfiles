#!/usr/bin/env bash
# dotfiles にある OpenCode 用の kata を登録する。
# kata の build.mjs で生成し直した後にも実行する。skills と agent は
# ~/.config/opencode へリンクし、生成物の再生成がそのまま反映される形にする。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
SRC="$REPO/agent-shared/kata/dist/opencode"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"

command -v opencode >/dev/null 2>&1 || { echo "kata-opencode-install: opencode CLI not found; skip"; exit 0; }
[ -d "$SRC/skills" ] && [ -d "$SRC/agent" ] || {
  echo "kata-opencode-install: $SRC has no generated skills/agents; run node agent-shared/kata/scripts/build.mjs" >&2
  exit 1
}

link_one() { # $1=source $2=destination
  local source_path="$1" dest_path="$2"
  if [ -L "$dest_path" ]; then
    [ "$(readlink "$dest_path")" = "$source_path" ] && return 0
    echo "kata-opencode-install: $dest_path is a symlink to an unexpected target; skip" >&2
    return 1
  fi
  if [ -e "$dest_path" ]; then
    echo "kata-opencode-install: $dest_path already exists; skip" >&2
    return 1
  fi
  ln -s "$source_path" "$dest_path"
}

failed=0
mkdir -p "$CONFIG_DIR/skills" "$CONFIG_DIR/agent" || exit 1
for src in "$SRC"/skills/*; do
  [ -d "$src" ] || continue
  link_one "$src" "$CONFIG_DIR/skills/$(basename "$src")" || failed=1
done
for src in "$SRC"/agent/*; do
  [ -f "$src" ] || continue
  link_one "$src" "$CONFIG_DIR/agent/$(basename "$src")" || failed=1
done
if [ -L "$CONFIG_DIR/kata" ] || [ ! -e "$CONFIG_DIR/kata" ]; then
  ln -sfn "$SRC" "$CONFIG_DIR/kata" || failed=1
fi
exit "$failed"
