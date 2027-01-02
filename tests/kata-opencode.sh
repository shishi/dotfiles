#!/usr/bin/env bash
set -euo pipefail

case "$(uname -s)" in
  MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;;
esac

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
dist="$repo/agent-shared/kata/dist/opencode"
config="$repo/opencode"

node "$repo/agent-shared/kata/scripts/build.mjs" --check >/dev/null
test -f "$dist/agent/kata-agent.md"
grep -q "^mode: subagent" "$dist/agent/kata-agent.md"
for skill in "$dist"/skills/*/SKILL.md; do test -f "$skill"; done
echo "PASS: opencode dist is generated and matches the source"

test_home="$(mktemp -d)"
server_pid=
trap 'if [ -n "$server_pid" ]; then kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true; fi; rm -rf "$test_home"' EXIT
mkdir -p "$test_home/node/node_modules/@opencode/plugin" "$test_home/standalone/opencode/skills" \
  "$test_home/.agent-shared"
ln -s "$repo/agent-shared/skills" "$test_home/.agent-shared/skills"
ln -s "$test_home/.agent-shared" "$test_home/.agents"
ln -s "$dist/skills" "$test_home/standalone/opencode/skills/kata"
printf '{"name":"@opencode/plugin","version":"0.0.0","type":"module","main":"index.js"}\n' \
  >"$test_home/node/node_modules/@opencode/plugin/package.json"
printf 'export const Plugin = { define: (value) => value }\n' >"$test_home/node/node_modules/@opencode/plugin/index.js"
cp "$config/plugin/shared-skills.js" "$test_home/node/shared-skills.js"
(
  cd "$test_home/node"
  HOME="$test_home" USERPROFILE="$test_home" XDG_CONFIG_HOME="$test_home/standalone" node --input-type=module -e '
    import plugin from "./shared-skills.js"
    const registered = new Map()
    const prompts = []
    await plugin.setup({
      command: { transform: async (fn) => fn({ add: (c) => registered.set(c.name, c) }) },
      session: { prompt: async (arg) => prompts.push(arg) },
    })
    if (registered.has("kata-mode")) {
      throw Error("The retired /kata-mode command is registered")
    }
    if (!registered.has("kata")) {
      throw Error("The shared /kata command is missing")
    }
    if (!registered.has("review-gate") || !registered.has("investigation-discipline")) {
      throw Error("Shared skills are missing from the command registry")
    }
    await registered.get("review-gate").execute({ sessionID: "s1", prompt: { text: "" }, delivery: "queue" })
    if (!prompts[0].text.includes("Review the current changes if no scope is specified.")) process.exit(2)
    await registered.get("review-gate").execute({ sessionID: "s1", prompt: { text: "literal '\''quoted'\'' 日本語" }, delivery: "queue" })
    if (!prompts[1].text.includes("Review the current changes if no scope is specified.")) process.exit(3)
    if (!prompts[1].text.endsWith("literal '\''quoted'\'' 日本語")) process.exit(4)
    await registered.get("kata").execute({ sessionID: "s1", prompt: { text: "literal '\''quoted'\'' 日本語" }, delivery: "queue" })
    if (prompts[2].text !== "Load the kata skill and follow it in this session.\n\nliteral '\''quoted'\'' 日本語") process.exit(5)
  '
)
echo "PASS: plugin registers /kata and preserves command arguments and defaults"

test -f "$config/opencode.json"
test -f "$repo/agent-shared/AGENTS.md"
test -f "$config/plugin/shared-skills.js"
for path in kata skills/kata agent/kata-agent.md agent/comment-sicko.md; do
  if [ -e "$config/$path" ] || [ -L "$config/$path" ]; then
    echo "FAIL: retired OpenCode entry $path is still managed" >&2
    exit 1
  fi
done
test ! -e "$config/cli.json"
test ! -e "$config/service.json"
mkdir -p "$test_home/.config/opencode"
ln -s "$config/opencode.json" "$test_home/.config/opencode/opencode.json"
ln -s "$config/skills" "$test_home/.config/opencode/skills"
ln -s "$config/agent" "$test_home/.config/opencode/agent"
ln -s "$repo/agent-shared/AGENTS.md" "$test_home/.config/opencode/AGENTS.md"
ln -s "$config/plugin" "$test_home/.config/opencode/plugin"
if command -v opencode >/dev/null; then
  cd "$test_home"
  export HOME="$test_home" USERPROFILE="$test_home" XDG_CONFIG_HOME="$test_home/.config"
  export XDG_DATA_HOME="$test_home/data" XDG_STATE_HOME="$test_home/state" XDG_CACHE_HOME="$test_home/cache"
  bash "$repo/tests/agent-evals/lib/timeout.sh" 120 opencode --standalone debug agents >agents.json
  for agent in correctness-reviewer spec-scope-reviewer; do
    grep -F "\"id\": \"$agent\"" agents.json >/dev/null
    echo "PASS: opencode discovers $agent from the managed config tree"
  done
  for agent in kata-agent comment-sicko; do
    if grep -F "\"id\": \"$agent\"" agents.json >/dev/null; then
      echo "FAIL: OpenCode still discovers the retired $agent agent" >&2
      exit 1
    fi
  done

  server_password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
  OPENCODE_PASSWORD="$server_password" \
    opencode serve --hostname 127.0.0.1 --port 0 >"$test_home/server.log" 2>&1 &
  server_pid=$!
  commands=
  skills=
  deadline=$((SECONDS + 20))
  while (( SECONDS < deadline )); do
    address=$(sed -nE 's/.*(http:\/\/127\.0\.0\.1:[0-9]+).*/\1/p' "$test_home/server.log" | head -n1)
    if [ -n "$address" ] &&
      commands=$(curl -fsS --max-time 2 --user "opencode:$server_password" "$address/api/command" 2>/dev/null) &&
      jq -e '.data | any(.name == "kata")' <<<"$commands" >/dev/null &&
      skills=$(curl -fsS --max-time 2 --user "opencode:$server_password" "$address/api/skill" 2>/dev/null) &&
      jq -e '.data | any(.id == "kata") and any(.id == "opencode-browse")' <<<"$skills" >/dev/null; then
      break
    fi
    sleep 0.2
  done
  for file in "$config"/skills/*/SKILL.md "$repo/agent-shared/skills/kata/SKILL.md"; do
    expected="$(basename "$(dirname "$file")")"
    if ! jq -e --arg id "$expected" '.data | any(.id == $id)' <<<"$skills" >/dev/null; then
      echo "FAIL: $expected is missing from OpenCode's skill registry" >&2
      exit 1
    fi
  done
  for file in "$repo"/agent-shared/skills/*/SKILL.md "$config"/skills/*/SKILL.md; do
    expected="$(basename "$(dirname "$file")")"
    if ! jq -e --arg name "$expected" '.data | any(.name == $name)' <<<"$commands" >/dev/null; then
      echo "FAIL: /$expected is missing from OpenCode's command registry" >&2
      exit 1
    fi
  done
  for name in deslop unslop; do
    shared="$repo/agent-shared/skills/$name/SKILL.md"
    if [ -f "$shared" ]; then
      path=$(jq -er --arg id "$name" '[.data[] | select(.id == $id)] | select(length == 1) | .[0].path' <<<"$skills")
      test "$path" -ef "$shared"
      test ! "$path" -ef "$dist/skills/$name/SKILL.md"
    fi
  done
  for file in "$dist"/skills/*/SKILL.md; do
    retired="$(basename "$(dirname "$file")")"
    if [ "$retired" = unslop ] && [ -f "$repo/agent-shared/skills/unslop/SKILL.md" ]; then
      continue
    fi
    if jq -e --arg name "$retired" '.data | any(.name == $name)' <<<"$commands" >/dev/null ||
      jq -e --arg id "$retired" '.data | any(.id == $id)' <<<"$skills" >/dev/null; then
      echo "FAIL: OpenCode still exposes the retired $retired skill" >&2
      exit 1
    fi
  done
  echo "PASS: OpenCode exposes the shared kata skill and /kata"
else
  echo "manual: opencode 自体の動作は、導入済みの端末でだけ確かめる"
fi
