#!/usr/bin/env bash
# Codex 用の pstack plugin が、取り込んだ上流の pstack と読み替え表から生成したものと一致することを確かめる。
# 生成器は、読み替え表に無い Cursor の名前と、plugin の外を指す相対リンクでも失敗する。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "ok: $1"; }
ng() { FAIL=$((FAIL + 1)); echo "NG: $1"; }

if out=$(node "$REPO/agent-shared/bin/pstack-codex.mjs" --check 2>&1); then
  ok "the Codex pstack plugin matches agent-shared/pstack and the Codex adapter"
else
  printf '%s\n' "$out"
  ng "the Codex pstack plugin is out of date or the adapter misses a Cursor name"
fi

plugin="$REPO/agent-shared/pstack-codex/marketplace/plugins/pstack"
missing=
for dir in "$REPO"/agent-shared/pstack/skills/*/; do
  name=$(basename "$dir")
  [ -f "$plugin/skills/$name/SKILL.md" ] || missing="$missing $name"
done
if [ -z "$missing" ]; then ok "every upstream skill is in the plugin"; else ng "skills missing from the plugin:$missing"; fi

for agent in "$REPO"/agent-shared/pstack/agents/*.md; do
  name=$(basename "$agent" .md)
  if [ -f "$REPO/codex/agents/$name.toml" ]; then ok "codex agent $name exists"; else ng "codex agent $name is missing"; fi
done

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
