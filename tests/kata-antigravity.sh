#!/usr/bin/env bash
set -euo pipefail
# kata の Antigravity 版が kata 本体の生成から決定的に生まれ、agy が検証できることを確かめる。

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
plugin="$repo/agent-shared/kata/dist/antigravity"

node "$repo/agent-shared/kata/scripts/build.mjs" --check >/dev/null
jq -e '.name == "kata"' "$plugin/plugin.json" >/dev/null
cmp "$repo/agent-shared/kata/dist/antigravity.md" "$plugin/docs/harness/antigravity.md"
for skill in "$plugin"/skills/*/SKILL.md; do test -f "$skill"; done
grep -Fq '../../docs/harness/antigravity.md' "$plugin/skills/kata-mode/SKILL.md"
if grep -rIn "interrogate" "$plugin" >/dev/null; then
  echo "NG: interrogate remains in the Antigravity kata plugin" >&2
  exit 1
fi
echo "PASS: kata antigravity manifest, adapter, and skills"

test_home="$(mktemp -d)"
trap 'rm -rf "$test_home"' EXIT
shared="$test_home/fixture/agent-shared"
mkdir -p "$shared/bin" "$test_home/fixture/claude"
cp -R "$repo/agent-shared/pstack" "$shared/"
cp -R "$repo/agent-shared/kata" "$shared/"
cp -R "$repo/claude/agents" "$test_home/fixture/claude/agents"
rm -rf "$shared/kata/dist"
cp "$repo/agent-shared/bin/pstack-plugin.mjs" "$shared/bin/"
node "$shared/kata/scripts/build.mjs" >/dev/null
diff -qr "$plugin" "$shared/kata/dist/antigravity" >/dev/null
cmp "$repo/agent-shared/kata/dist/antigravity.md" "$shared/kata/dist/antigravity.md"
echo drift >>"$shared/kata/dist/antigravity.md"
if node "$shared/kata/scripts/build.mjs" --check >"$test_home/check.log" 2>&1; then exit 1; fi
grep -Fq "agent-shared/kata/dist/antigravity.md" "$test_home/check.log"
echo "PASS: fixture regeneration and drift detection"

if command -v agy >/dev/null; then
  export HOME="$test_home"
  case "$(uname -s)" in
    MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict USERPROFILE="$(cygpath -w "$HOME")" ;;
  esac
  mkdir -p "$HOME/.gemini/config/plugins"
  ln -s "$plugin" "$HOME/.gemini/config/plugins/kata"
  (
    cd "$HOME"
    agy plugin validate .gemini/config/plugins/kata --strict --json >/dev/null
    agy plugin list --json >plugins.json
    # Windows の jq は CRLF で出力する版がある。
    jq -er '.[] | select(.name == "kata" and .enabled) | .agents[]' plugins.json | tr -d '\r' | sort >loaded-agents
    printf '%s\n' comment-sicko correctness-reviewer kata-agent spec-scope-reviewer | sort >expected-agents
    diff -u expected-agents loaded-agents
    jq -er '.[] | select(.name == "kata" and .enabled) | .skills[]' plugins.json | tr -d '\r' | sort >loaded
    for skill in "$plugin"/skills/*/SKILL.md; do basename "$(dirname "$skill")"; done | sort >expected
    diff -u expected loaded
  )
  echo "PASS: agy validates the kata plugin and discovers every skill"
else
  echo "manual: agy 自体の動作は、導入済みの端末でだけ確かめる"
fi
