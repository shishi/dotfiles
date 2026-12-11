#!/usr/bin/env bash
set -euo pipefail
# kata の Antigravity 版が、変換と読み替え表から決定的に生成され、agy が検証できることを確かめる。

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
plugin="$repo/agent-shared/kata-antigravity/plugin"

node "$repo/agent-shared/bin/kata-antigravity.mjs" --check
jq -e '.name == "kata"' "$plugin/plugin.json" >/dev/null
cmp "$repo/agent-shared/kata-antigravity/antigravity.md" "$plugin/docs/harness/antigravity.md"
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
mkdir -p "$shared/bin"
cp -R "$repo/agent-shared/pstack" "$shared/"
cp -R "$repo/agent-shared/kata" "$shared/"
rm -rf "$shared/kata/dist"
cp "$repo/agent-shared/bin/pstack-plugin.mjs" "$repo/agent-shared/bin/kata-antigravity.mjs" "$shared/bin/"
cp -R "$repo/agent-shared/kata-antigravity" "$shared/"
node "$shared/bin/kata-antigravity.mjs"
cmp "$repo/agent-shared/kata-antigravity/antigravity.md" "$shared/kata-antigravity/antigravity.md"
echo drift >>"$shared/kata-antigravity/antigravity.md"
if node "$shared/bin/kata-antigravity.mjs" --check >"$test_home/check.log"; then exit 1; fi
grep -Fxq agent-shared/kata-antigravity/antigravity.md "$test_home/check.log"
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
    jq -er '.[] | select(.name == "kata" and .enabled) | .skills[]' plugins.json | sort >loaded
    for skill in "$plugin"/skills/*/SKILL.md; do basename "$(dirname "$skill")"; done | sort >expected
    diff -u expected loaded
  )
  echo "PASS: agy validates the kata plugin and discovers every skill"
fi
