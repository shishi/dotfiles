#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
plugin="$repo/agent-shared/pstack-antigravity/plugin"
upstream="$repo/agent-shared/pstack"

node "$repo/agent-shared/bin/pstack-antigravity.mjs" --check
jq -e '.name == "pstack"' "$plugin/plugin.json" >/dev/null
cmp "$repo/agent-shared/pstack-antigravity/antigravity.md" "$plugin/docs/harness/antigravity.md"
pin=$(sed -n 's|.*/tree/\([0-9a-f]\{40\}\)/pstack$|\1|p' "$upstream/UPSTREAM")
test -n "$pin"
grep -Fq "/blob/$pin/pstack/docs/harness/claude-code.md)" "$plugin/docs/harness/antigravity.md"
test_home=$(mktemp -d)
trap 'rm -rf "$test_home"' EXIT
shared="$test_home/fixture/agent-shared"
mkdir -p "$shared/bin" "$shared/pstack-antigravity"
cp -R "$upstream" "$shared/"
cp "$repo/agent-shared/bin/"{pstack-antigravity,pstack-plugin}.mjs "$shared/bin/"
cp "$repo/agent-shared/pstack-antigravity/adapter.json" "$shared/pstack-antigravity/"
node "$shared/bin/pstack-antigravity.mjs"
cmp "$repo/agent-shared/pstack-antigravity/antigravity.md" "$shared/pstack-antigravity/antigravity.md"
echo drift >>"$shared/pstack-antigravity/antigravity.md"
if node "$shared/bin/pstack-antigravity.mjs" --check >"$test_home/check.log"; then exit 1; fi
grep -Fxq agent-shared/pstack-antigravity/antigravity.md "$test_home/check.log"
cp "$repo/agent-shared/pstack-antigravity/antigravity.md" "$shared/pstack-antigravity/"
python3 - "$shared/pstack-antigravity/plugin/plugin.json" <<'PY'
from pathlib import Path
import sys
path = Path(sys.argv[1])
path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
PY
if node "$shared/bin/pstack-antigravity.mjs" --check >"$test_home/check.log"; then exit 1; fi
grep -Fxq agent-shared/pstack-antigravity/plugin/plugin.json "$test_home/check.log"
for skill in "$upstream"/skills/*/SKILL.md; do
  test -f "$plugin/${skill#"$upstream"/}"
done
grep -Fq '../../docs/harness/antigravity.md' "$plugin/skills/poteto-mode/SKILL.md"
echo "PASS: native manifest, adapter and upstream skills"

if command -v agy >/dev/null; then
  export HOME="$test_home"
  case "$(uname -s)" in
    MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict USERPROFILE="$(cygpath -w "$HOME")" ;;
  esac
  mkdir -p "$HOME/.gemini/config/plugins"
  ln -s "$plugin" "$HOME/.gemini/config/plugins/pstack"
  (
    cd "$HOME"
    agy plugin validate .gemini/config/plugins/pstack --strict --json >/dev/null
    agy plugin list --json >plugins.json
    jq -er '.[] | select(.name == "pstack" and .enabled) | .skills[]' plugins.json | sort >loaded
    for skill in "$upstream"/skills/*/SKILL.md; do basename "$(dirname "$skill")"; done | sort >expected
    diff -u expected loaded
  )
  echo "PASS: agy validates the plugin and discovers every upstream skill"
fi
