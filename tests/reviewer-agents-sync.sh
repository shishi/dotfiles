#!/usr/bin/env bash
# review-gate の観点レーン agent について、claude/agents/<name>.md(観点の単一ソース)と
# codex/agents/<name>.toml の developer_instructions、opencode/agent/<name>.md、
# Antigravity の dotfiles-reviewers plugin 内の同名 agent が同一本文である契約を検証する。
# Codex の subagent は sandbox で ~/.claude を読めないため toml へ複製せざるを得ず、
# この検査が複製間のドリフトを検出する唯一の機構になる。
set -u
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
FAIL=0
work=$(mktemp -d) || exit 1
trap 'rm -rf "$work"' EXIT
cp -R "$REPO/antigravity/plugins/dotfiles-reviewers" "$work/" || exit 1
for name in spec-scope-reviewer correctness-reviewer; do
  md="$REPO/claude/agents/$name.md"
  toml="$REPO/codex/agents/$name.toml"
  oc="$REPO/opencode/agent/$name.md"
  agy="$work/dotfiles-reviewers/agents/$name.md"
  for f in "$toml" "$oc" "$agy"; do
    [ -f "$f" ] || { echo "NG: $name ($f missing)"; FAIL=$((FAIL + 1)); }
  done
  [ "$FAIL" = 0 ] || continue
  if "${PYTHON:-python3}" - "$md" "$toml" "$oc" "$agy" <<'PY'
import re, sys, tomllib
def body_of(path):
    text = open(path, encoding="utf-8").read()
    return re.split(r'^---\n.*?^---\n', text, maxsplit=1, flags=re.S | re.M)[1].strip('\n')
md = open(sys.argv[1], encoding="utf-8").read()
body = re.split(r'^---\n.*?^---\n', md, maxsplit=1, flags=re.S | re.M)[1].strip('\n')
ins = tomllib.load(open(sys.argv[2], 'rb'))['developer_instructions'].strip('\n')
ok = body == ins and body == body_of(sys.argv[3]) and body == body_of(sys.argv[4])
sys.exit(0 if ok else 1)
PY
  then echo "ok: $name"; else echo "NG: $name (codex/opencode/antigravity copies differ from md body)"; FAIL=$((FAIL + 1)); fi
done
[ "$FAIL" = 0 ]
