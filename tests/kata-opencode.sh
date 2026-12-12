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
test -L "$config/AGENTS.md"
test -f "$config/AGENTS.md"
test -f "$config/commands/kata-mode.md"
case "$(readlink "$config/skills/kata-mode")" in
  /*) echo "FAIL: opencode skill links must be relative" >&2; exit 1 ;;
esac
test ! -e "$config/cli.json"
test ! -e "$config/service.json"
echo "PASS: managed opencode tree links into the generated dist and runtime files stay outside the repo"

test_home="$(mktemp -d)"
server_pid=
trap 'if [ -n "$server_pid" ]; then kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true; fi; rm -rf "$test_home"' EXIT
mkdir -p "$test_home/.config/opencode"
ln -s "$config/opencode.json" "$test_home/.config/opencode/opencode.json"
ln -s "$config/skills" "$test_home/.config/opencode/skills"
ln -s "$config/agent" "$test_home/.config/opencode/agent"
ln -s "$config/kata" "$test_home/.config/opencode/kata"
ln -s "$config/AGENTS.md" "$test_home/.config/opencode/AGENTS.md"
ln -s "$config/commands" "$test_home/.config/opencode/commands"
ln -s "$config/plugin" "$test_home/.config/opencode/plugin"
if command -v opencode >/dev/null; then
  cd "$test_home"
  export HOME="$test_home" XDG_CONFIG_HOME="$test_home/.config"
  export XDG_DATA_HOME="$test_home/data" XDG_STATE_HOME="$test_home/state" XDG_CACHE_HOME="$test_home/cache"
  timeout 120 opencode --standalone debug agents 2>/dev/null \
    | grep -q '"id": "kata-agent"'
  echo "PASS: opencode discovers the kata-agent from the managed config tree"

  server_password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  OPENCODE_PASSWORD="$server_password" \
    opencode serve --hostname 127.0.0.1 --port 0 >"$test_home/server.log" 2>&1 &
  server_pid=$!
  commands=
  deadline=$((SECONDS + 20))
  while (( SECONDS < deadline )); do
    address=$(sed -nE 's/.*(http:\/\/127\.0\.0\.1:[0-9]+).*/\1/p' "$test_home/server.log" | head -n1)
    if [ -n "$address" ] &&
      commands=$(curl -fsS --max-time 2 --user "opencode:$server_password" --get \
        --data-urlencode "location[directory]=$test_home" "$address/api/command" 2>/dev/null) &&
      jq -e '.data | any(.name == "kata-mode")' <<<"$commands" >/dev/null; then
      break
    fi
    sleep 0.2
  done
  if ! jq -e '.data | any(.name == "kata-mode")' <<<"$commands" >/dev/null; then
    echo "FAIL: OpenCode's command registry did not load /kata-mode" >&2
    exit 1
  fi
  if ! jq -e '.data | any(.name == "review-gate")' <<<"$commands" >/dev/null; then
    echo "FAIL: /review-gate is missing from OpenCode's command registry" >&2
    exit 1
  fi
  echo "PASS: OpenCode registers /review-gate as a slash command"
fi
