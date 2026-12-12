#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$HOME/.claude"
for f in CLAUDE.md settings.json hooks; do
  ln -sfn "$here/claude/$f" "$HOME/.claude/$f"
done
ln -sfn "$here/agent-shared/skills" "$HOME/.claude/skills"
