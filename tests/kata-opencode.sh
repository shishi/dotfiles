#!/usr/bin/env bash
set -euo pipefail
# kata の OpenCode 版が生成され、一時 HOME へ導入して agent と skill が認識されることを確かめる。

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
dist="$repo/agent-shared/kata/dist/opencode"

node "$repo/agent-shared/kata/scripts/build.mjs" --check >/dev/null
test -f "$dist/agent/kata-agent.md"
grep -q "^mode: subagent" "$dist/agent/kata-agent.md"
for skill in "$dist"/skills/*/SKILL.md; do test -f "$skill"; done
echo "PASS: opencode dist is generated and matches the source"

test_home="$(mktemp -d)"
trap 'rm -rf "$test_home"' EXIT
mkdir -p "$test_home/.config/opencode/skills"
printf 'keep\n' >"$test_home/.config/opencode/skills/existing-skill.txt"
if HOME="$test_home" bash "$repo/agent-shared/bin/kata-opencode-install.sh"; then
  test -L "$test_home/.config/opencode/skills/kata-mode"
  test -L "$test_home/.config/opencode/agent/kata-agent.md"
  test -f "$test_home/.config/opencode/skills/existing-skill.txt"
  echo "PASS: install links kata skills and agents without removing existing entries"
else
  echo "FAIL: kata-opencode-install.sh failed in the temporary home" >&2
  exit 1
fi

if command -v opencode >/dev/null; then
  HOME="$test_home" timeout 120 opencode --standalone debug agents 2>/dev/null \
    | grep -q '"id": "kata-agent"'
  echo "PASS: opencode discovers the kata-agent from the temporary home"
fi
