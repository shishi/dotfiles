#!/usr/bin/env bash
set -euo pipefail
# kata の OpenCode 版が生成され、dotfiles 管理の opencode/ から認識されることを確かめる。

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
dist="$repo/agent-shared/kata/dist/opencode"
config="$repo/opencode"

node "$repo/agent-shared/kata/scripts/build.mjs" --check >/dev/null
test -f "$dist/agent/kata-agent.md"
grep -q "^mode: subagent" "$dist/agent/kata-agent.md"
for skill in "$dist"/skills/*/SKILL.md; do test -f "$skill"; done
echo "PASS: opencode dist is generated and matches the source"

test -f "$config/opencode.json"
test -L "$config/skills/kata-mode"
test -f "$config/skills/kata-mode/SKILL.md"
test -L "$config/agent/kata-agent.md"
test -f "$config/agent/kata-agent.md"
test -L "$config/kata"
case "$(readlink "$config/skills/kata-mode")" in
  /*) echo "FAIL: opencode skill links must be relative" >&2; exit 1 ;;
esac
git -C "$repo" check-ignore -q opencode/cli.json
git -C "$repo" check-ignore -q opencode/service.json
echo "PASS: managed opencode tree links into the generated dist and runtime files stay ignored"

test_home="$(mktemp -d)"
trap 'rm -rf "$test_home"' EXIT
mkdir -p "$test_home/.config"
ln -s "$config" "$test_home/.config/opencode"
if command -v opencode >/dev/null; then
  HOME="$test_home" timeout 120 opencode --standalone debug agents 2>/dev/null \
    | grep -q '"id": "kata-agent"'
  echo "PASS: opencode discovers the kata-agent from the managed config tree"
fi
