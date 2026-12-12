#!/usr/bin/env bash
# 各設定をホームディレクトリへ symlink で配備する
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)

link() { # $1=repo 内のパス $2=配備先
  mkdir -p "$(dirname "$2")"
  ln -sfn "$here/$1" "$2"
}

link fish/config.fish "$HOME/.config/fish/config.fish"
for f in "$here"/fish/conf.d/*.fish; do
  [ -e "$f" ] || continue
  link "fish/conf.d/$(basename "$f")" "$HOME/.config/fish/conf.d/$(basename "$f")"
done
for f in "$here"/bin/*; do
  [ -e "$f" ] || continue
  link "bin/$(basename "$f")" "$HOME/.local/bin/$(basename "$f")"
done
link "agent-shared/skills" "$HOME/.claude/skills"
link "agent-shared/skills" "$HOME/.codex/skills"
