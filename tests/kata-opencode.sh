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
test -f "$repo/agent-shared/AGENTS.md"
test -f "$config/plugin/shared-skills.js"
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
ln -s "$repo/agent-shared/AGENTS.md" "$test_home/.config/opencode/AGENTS.md"
ln -s "$config/plugin" "$test_home/.config/opencode/plugin"
# 共有 skill は互換経路 (~/.agents/skills) からも届くため、vendor 側の形も合わせる。
mkdir -p "$test_home/.agent-shared"
ln -s "$repo/agent-shared/skills" "$test_home/.agent-shared/skills"
ln -s "$test_home/.agent-shared" "$test_home/.agents"
if command -v opencode >/dev/null; then
  cd "$test_home"
  export HOME="$test_home" XDG_CONFIG_HOME="$test_home/.config"
  export XDG_DATA_HOME="$test_home/data" XDG_STATE_HOME="$test_home/state" XDG_CACHE_HOME="$test_home/cache"
  bash "$repo/tests/agent-evals/lib/timeout.sh" 120 opencode --standalone debug agents \
    | grep '"id": "kata-agent"' >/dev/null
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
  for file in "$repo"/agent-shared/skills/*/SKILL.md "$config"/skills/*/SKILL.md; do
    expected="$(basename "$(dirname "$file")")"
    if ! jq -e --arg name "$expected" '.data | any(.name == $name)' <<<"$commands" >/dev/null; then
      echo "FAIL: /$expected is missing from OpenCode's command registry" >&2
      exit 1
    fi
  done
  echo "PASS: OpenCode registers shared and kata skills as slash commands"

  # 登録だけでなく、実行時に渡す文面まで確かめる (引数省略時の既定範囲と逐語性)。
  mkdir -p "$test_home/node/node_modules/@opencode/plugin"
  printf '{"name":"@opencode/plugin","version":"0.0.0","type":"module","main":"index.js"}\n' \
    >"$test_home/node/node_modules/@opencode/plugin/package.json"
  printf 'export const Plugin = { define: (value) => value }\n' \
    >"$test_home/node/node_modules/@opencode/plugin/index.js"
  cp "$config/plugin/shared-skills.js" "$test_home/node/shared-skills.js"
  (
    cd "$test_home/node"
    node --input-type=module -e '
      import plugin from "./shared-skills.js"
      const registered = new Map()
      const prompts = []
      await plugin.setup({
        command: { transform: async (fn) => fn({ add: (c) => registered.set(c.name, c) }) },
        session: { prompt: async (arg) => prompts.push(arg) },
      })
      if (!registered.has("review-gate") || !registered.has("investigation-discipline")) process.exit(1)
      await registered.get("review-gate").execute({ sessionID: "s1", prompt: { text: "" }, delivery: "queue" })
      if (!prompts[0].text.includes("Review the current changes if no scope is specified.")) process.exit(2)
      await registered.get("review-gate").execute({ sessionID: "s1", prompt: { text: "literal '\''quoted'\'' 日本語" }, delivery: "queue" })
      if (!prompts[1].text.includes("Review the current changes if no scope is specified.")) process.exit(3)
      if (!prompts[1].text.endsWith("literal '\''quoted'\'' 日本語")) process.exit(4)
    '
  ) || { echo "FAIL: plugin command text does not preserve arguments or the default scope" >&2; exit 1; }
  echo "PASS: plugin commands pass literal arguments and the review-gate default scope"
fi
