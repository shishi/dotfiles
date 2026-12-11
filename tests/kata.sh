#!/usr/bin/env bash
# kata の生成物が、取り込んだ上流 pstack と kata の変換・方針から決定的に生成され、
# Interrogate の残存・Arena の実装競争・名前空間の漏れが無いことを確かめる。
# 実 CLI (claude / codex) がある端末では manifest の検証と marketplace 登録も試す。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
echo "claude: $(claude --version 2>/dev/null || echo unavailable)"
echo "codex: $(codex --version 2>/dev/null || echo unavailable)"
KATA="$REPO/agent-shared/kata"
PASS=0
FAIL=0
SKIP=0

ok() { PASS=$((PASS + 1)); echo "ok: $1"; }
ng() { FAIL=$((FAIL + 1)); echo "NG: $1"; }
skip() { SKIP=$((SKIP + 1)); echo "skip: $1"; }

check() { # check <label> <command...>
  local label=$1
  shift
  if out=$("$@" 2>&1); then ok "$label"; else printf '%s\n' "$out"; ng "$label"; fi
}

check "kata validate passes" node "$KATA/scripts/validate.mjs"
if node "$KATA/scripts/build.mjs" --check --dist-root "$REPO" >/dev/null 2>&1; then
  ng "build refuses the repository root as --dist-root"
else
  ok "build refuses the repository root as --dist-root"
fi
if node "$KATA/scripts/build.mjs" --check --dist-root >/dev/null 2>&1; then
  ng "build refuses a missing --dist-root argument"
else
  ok "build refuses a missing --dist-root argument"
fi
check "kata build --check passes (no drift)" node "$KATA/scripts/build.mjs" --check

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# 決定的であること: 2 回生成して比較し、commit 済みの dist とも一致する。
if node "$KATA/scripts/build.mjs" --dist-root "$tmp/a" >/dev/null 2>&1 &&
  node "$KATA/scripts/build.mjs" --dist-root "$tmp/b" >/dev/null 2>&1 &&
  diff -qr "$tmp/a" "$tmp/b" >/dev/null 2>&1 &&
  diff -qr "$tmp/a" "$KATA/dist" >/dev/null 2>&1; then
  ok "kata build is deterministic and matches the committed dist"
else
  ng "kata build is deterministic and matches the committed dist"
fi

claude_plugin="$KATA/dist/claude"
codex_plugin="$KATA/dist/codex/plugins/kata"

if [ -f "$claude_plugin/.claude-plugin/plugin.json" ] &&
  grep -q '"name": "kata"' "$claude_plugin/.claude-plugin/plugin.json"; then
  ok "Claude dist is a kata plugin"
else
  ng "Claude dist is a kata plugin"
fi

if [ -f "$codex_plugin/.codex-plugin/plugin.json" ] &&
  grep -q '"name": "kata"' "$codex_plugin/.codex-plugin/plugin.json" &&
  grep -q '"name": "kata-codex"' "$KATA/dist/codex/.agents/plugins/marketplace.json"; then
  ok "Codex dist is a kata plugin in a kata-codex marketplace"
else
  ng "Codex dist is a kata plugin in a kata-codex marketplace"
fi

if [ -f "$KATA/dist/codex/agents/kata-agent.toml" ] && [ -f "$KATA/dist/codex/agents/comment-sicko.toml" ] &&
  [ ! -e "$KATA/dist/codex/agents/poteto-agent.toml" ]; then
  ok "Codex kata agents are generated (kata-agent, no poteto-agent)"
else
  ng "Codex kata agents are generated (kata-agent, no poteto-agent)"
fi

if grep -rI -i "interrogate" "$KATA/dist" >/dev/null 2>&1; then
  ng "no interrogate remains in either dist"
else
  ok "no interrogate remains in either dist"
fi

if grep -rI "poteto" "$KATA/dist" --exclude-dir=harness --exclude=LICENSE >/dev/null 2>&1; then
  ng "no poteto name remains outside the harness adapters and LICENSE"
else
  ok "no poteto name remains outside the harness adapters and LICENSE"
fi

for skill in kata-mode arena architect swarm no-comments unslop setup-kata; do
  if [ -f "$claude_plugin/skills/$skill/SKILL.md" ] && [ -f "$codex_plugin/skills/$skill/SKILL.md" ]; then
    ok "skill $skill exists in both dists"
  else
    ng "skill $skill exists in both dists"
  fi
done

upstream_principles=$(find "$REPO/agent-shared/pstack/skills" -maxdepth 1 -name 'principle-*' | wc -l)
dist_principles=$(find "$claude_plugin/skills" -maxdepth 1 -name 'principle-*' | wc -l)
if [ "$upstream_principles" = "$dist_principles" ]; then
  ok "all $upstream_principles principle skills are maintained"
else
  ng "all principle skills are maintained (upstream=$upstream_principles dist=$dist_principles)"
fi

if grep -q "Design only" "$claude_plugin/skills/arena/SKILL.md" &&
  grep -q "review-gate" "$claude_plugin/skills/kata-mode/SKILL.md" &&
  grep -q "review-gate" "$codex_plugin/skills/kata-mode/SKILL.md" &&
  grep -q "scoped" "$claude_plugin/agents/kata-agent.md"; then
  ok "arena is design-only, kata-mode delegates review to review-gate, kata-agent has scoped mode"
else
  ng "arena is design-only, kata-mode delegates review to review-gate, kata-agent has scoped mode"
fi

if grep -Eq 'claude-(opus|sonnet|fable|haiku)-[0-9]' "$claude_plugin/agents/kata-agent.md" "$KATA/dist/codex/agents/kata-agent.toml"; then
  ng "kata-agent carries no versioned model slug"
else
  ok "kata-agent carries no versioned model slug"
fi

check "measurement record/aggregate behaves (dedup, rates, compare)" \
  python3 "$REPO/tests/kata-measurement.py" "$KATA/scripts/kata-record.py" "$KATA/scripts/kata-usage.py"

# validate が壊れた生成物を落とすこと: interrogate の語を混ぜた写しで失敗する。
mkdir -p "$tmp/bad"
cp -R "$KATA/dist/claude" "$tmp/bad/claude"
cp -R "$KATA/dist/codex" "$tmp/bad/codex"
printf '\ninterrogate\n' >>"$tmp/bad/claude/skills/kata-mode/SKILL.md"
if node "$KATA/scripts/validate.mjs" --dist-root "$tmp/bad" >/dev/null 2>&1; then
  ng "validate rejects a dist with a remaining interrogate reference"
else
  ok "validate rejects a dist with a remaining interrogate reference"
fi

# validate の負例: marketplace 名の不正・壊れた TOML・__pycache__ 混入を落とす。
for mut in marketplace toml pycache; do
  mkdir -p "$tmp/bad-$mut"
  cp -R "$KATA/dist/claude" "$tmp/bad-$mut/claude"
  cp -R "$KATA/dist/codex" "$tmp/bad-$mut/codex"
  case "$mut" in
    marketplace)
      python3 -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['name']='wrong-name'; json.dump(d, open(p,'w'))" "$tmp/bad-$mut/codex/.agents/plugins/marketplace.json"
      ;;
    toml)
      printf '\ngarbage [[[\n' >>"$tmp/bad-$mut/codex/agents/kata-agent.toml"
      ;;
    pycache)
      mkdir -p "$tmp/bad-$mut/claude/tools/__pycache__"
      printf 'x' >"$tmp/bad-$mut/claude/tools/__pycache__/kata-usage.cpython-314.pyc"
      ;;
  esac
  if node "$KATA/scripts/validate.mjs" --dist-root "$tmp/bad-$mut" >/dev/null 2>&1; then
    ng "validate rejects a dist with $mut corruption"
  else
    ok "validate rejects a dist with $mut corruption"
  fi
done

# sync の分類: 実 inventory を渡し、新しい Skill は未分類、適応対象は classified、除外対象は excludedChanged と断言する。
if classify_out=$(node --input-type=module -e "
import { readFileSync } from 'node:fs';
import { classifyPaths } from '$KATA/scripts/sync.mjs';
const inventory = JSON.parse(readFileSync('$KATA/inventory.json', 'utf8'));
console.log(JSON.stringify(classifyPaths([
  'pstack/skills/brand-new/SKILL.md',
  'pstack/skills/arena/SKILL.md',
  'pstack/automations/benny/README.md',
], inventory)));
" 2>&1) && printf '%s' "$classify_out" | python3 -c "
import json, sys
r = json.load(sys.stdin)
assert r['unclassified'] == ['skills/brand-new/SKILL.md'], r
assert [c['path'] for c in r['classified']] == ['skills/arena/SKILL.md', 'automations/benny/README.md'], r
assert [c['strategy'] for c in r['classified']] == ['adapt', 'exclude'], r
assert r['excludedChanged'] == ['automations/benny/README.md'], r
"; then
  ok "sync classifies new, adapted and excluded upstream changes"
else
  printf '%s\n' "$classify_out"
  ng "sync classifies new, adapted and excluded upstream changes"
fi

# sync の取り込み: 分類済みの変更だけを pin へ取り込み、未分類の変更は拒否する。
fixture="$tmp/fixture-src"
mkdir -p "$fixture/pstack/skills/arena" "$tmp/vendored-copy/pstack/skills/arena"
git -C "$fixture" init -q
git -C "$fixture" config user.email kata-test@example.invalid
git -C "$fixture" config user.name kata-test
printf '{"name":"pstack","version":"0.0.1"}\n' >"$fixture/pstack/plugin.json"
printf 'arena A\n' >"$fixture/pstack/skills/arena/SKILL.md"
git -C "$fixture" add -A
git -C "$fixture" commit -qm A
commit_a=$(git -C "$fixture" rev-parse HEAD)
printf '{"name":"pstack","version":"0.0.2"}\n' >"$fixture/pstack/plugin.json"
printf 'arena B\n' >"$fixture/pstack/skills/arena/SKILL.md"
git -C "$fixture" add -A
git -C "$fixture" commit -qm B
commit_b=$(git -C "$fixture" rev-parse HEAD)
printf 'arena A\n' >"$tmp/vendored-copy/pstack/skills/arena/SKILL.md"
printf '{"name":"pstack","version":"0.0.1"}\n' >"$tmp/vendored-copy/pstack/plugin.json"
printf 'pin\n' >"$tmp/vendored-copy/pstack/UPSTREAM"
python3 - "$tmp/upstream.json" "$tmp/inventory.json" "$commit_a" <<'PY'
import json, sys
upstream_path, inventory_path, commit_a = sys.argv[1], sys.argv[2], sys.argv[3]
json.dump({
    "repository": "https://example.invalid/cursor-plugins",
    "commit": commit_a, "version": "0.0.1", "kataVersion": "0.1.0",
    "sourceTree": "agent-shared/pstack",
}, open(upstream_path, "w"))
json.dump({
    "upstream": {"commit": commit_a, "version": "0.0.1"},
    "components": [
        {"id": "arena", "upstreamPath": "skills/arena", "kind": "skill",
         "strategy": "adapt", "kataPath": "skills/arena", "note": "fixture"},
        {"id": "plugin-manifest", "upstreamPath": "plugin.json", "kind": "manifest",
         "strategy": "adapt", "kataPath": None, "note": "fixture"},
    ],
}, open(inventory_path, "w"))
PY
sync_env() {
  env KATA_UPSTREAM_URL="$fixture" KATA_UPSTREAM_CACHE="$tmp/sync-cache" \
    KATA_UPSTREAM_JSON="$tmp/upstream.json" KATA_INVENTORY_JSON="$tmp/inventory.json" \
    KATA_PSTACK_DIR="$tmp/vendored-copy/pstack" node "$KATA/scripts/sync.mjs" "$@"
}
if sync_env --update-pin >/dev/null 2>&1 &&
  grep -q "arena B" "$tmp/vendored-copy/pstack/skills/arena/SKILL.md" &&
  grep -q "$commit_b" "$tmp/upstream.json"; then
  ok "sync --update-pin imports a classified upstream change"
else
  ng "sync --update-pin imports a classified upstream change"
fi
mkdir -p "$fixture/pstack/skills/brand-new"
printf 'new\n' >"$fixture/pstack/skills/brand-new/SKILL.md"
git -C "$fixture" add -A
git -C "$fixture" commit -qm C
if sync_env --update-pin >/dev/null 2>&1; then
  ng "sync --update-pin refuses an unclassified upstream change"
else
  ok "sync --update-pin refuses an unclassified upstream change"
fi
rm -rf "$fixture/pstack/skills/brand-new"
ln -s SKILL.md "$fixture/pstack/skills/arena/link-skill"
git -C "$fixture" add -A
git -C "$fixture" commit -qm D
if sync_out=$(sync_env --update-pin 2>&1); then
  ng "sync --update-pin reports a symlink-bearing archive instead of a stack trace"
else
  case "$sync_out" in
    *"cannot be imported safely"*) ok "sync --update-pin reports a symlink-bearing archive instead of a stack trace" ;;
    *) printf '%s\n' "$sync_out"; ng "sync --update-pin reports a symlink-bearing archive instead of a stack trace" ;;
  esac
fi
if grep -q "$commit_b" "$tmp/upstream.json" && ! ls "$tmp"/kata-sync-work-* >/dev/null 2>&1; then
  ok "sync refusal keeps the pin and leaves no work directory"
else
  ng "sync refusal keeps the pin and leaves no work directory"
fi

# 既存の pstack 生成器を壊していないこと。
check "existing Codex pstack generator still in sync" node "$REPO/agent-shared/bin/pstack-codex.mjs" --check
check "existing Antigravity pstack generator still in sync" node "$REPO/agent-shared/bin/pstack-antigravity.mjs" --check

# 実 CLI の検証 (ある端末だけ。無い端末では成功と数えない)。
if command -v claude >/dev/null 2>&1; then
  check "claude plugin validate accepts the Claude dist" claude plugin validate "$claude_plugin"
  saved_claude_home=${CLAUDE_CONFIG_DIR:-}
  export CLAUDE_CONFIG_DIR="$tmp/claude-home"
  mkdir -p "$CLAUDE_CONFIG_DIR"
  if claude plugin marketplace add "$claude_plugin" >/dev/null 2>&1 &&
    claude plugin install kata@kata-local >/dev/null 2>&1 &&
    claude plugin list 2>&1 | grep -q "kata@kata-local" &&
    claude plugin details kata@kata-local 2>&1 | grep -q "kata-mode"; then
    ok "claude marketplace add/install sees kata@kata-local"
  else
    ng "claude marketplace add/install sees kata@kata-local"
  fi
  if [ -n "$saved_claude_home" ]; then export CLAUDE_CONFIG_DIR="$saved_claude_home"; else unset CLAUDE_CONFIG_DIR; fi
else
  skip "claude CLI not found"
fi

if command -v codex >/dev/null 2>&1; then
  export CODEX_HOME="$tmp/codex-home"
  mkdir -p "$CODEX_HOME"
  if out=$(codex plugin marketplace add "$KATA/dist/codex" 2>&1) &&
    codex plugin marketplace list 2>&1 | grep -q "kata" &&
    codex plugin add kata@kata-codex >/dev/null 2>&1 &&
    codex plugin list 2>&1 | grep -q "kata@kata-codex"; then
    ok "codex marketplace add/list and plugin add see kata"
  else
    printf '%s\n' "$out"
    ng "codex marketplace add/list and plugin add see kata"
  fi
  unset CODEX_HOME
else
  skip "codex CLI not found"
fi

# Codex の対話実行スモークも任意実行に含める。一時 home には認証が無いため、
# 失敗したときは理由を記録して skip とし、成功扱いにしない。
if [ "${KATA_SMOKE:-}" = 1 ]; then
  if command -v codex >/dev/null 2>&1; then
    smoke_cwd="$tmp/smoke-cwd"
    mkdir -p "$smoke_cwd/.agents"
    ln -sfn "$codex_plugin/skills" "$smoke_cwd/.agents/skills"
    if out=$(cd "$smoke_cwd" && CODEX_HOME="$tmp/codex-home" timeout 120 codex exec -s read-only "List the kata skills you can see in your catalog. If kata-mode is listed, reply with exactly: codex-ok kata-mode. Otherwise reply: no-kata." 2>&1); then
      if printf '%s\n' "$out" | grep -q "codex-ok" && printf '%s\n' "$out" | grep -q "kata-mode"; then
        ok "smoke: Codex exec sees kata skills and replies"
      else
        skip "smoke: Codex exec completed without the expected kata-mode reply"
      fi
    else
      printf '%s\n' "$out" | tail -c 500
      skip "smoke: Codex exec stopped in the unauthenticated temporary home (constraint, not a pass)"
    fi
  else
    skip "smoke: codex CLI not found"
  fi
fi

# 任意実行のスモーク (KATA_SMOKE=1 のときだけ。quota を使うため既定では走らない)。
# 断言は親の最終文だけでなく起動統計 (spawned 件数と型) まで見る。
if [ "${KATA_SMOKE:-}" = 1 ]; then
  if command -v claude >/dev/null 2>&1; then
    smoke_cwd="$tmp/smoke-cwd"
    mkdir -p "$smoke_cwd"
    if out=$(cd "$smoke_cwd" && timeout 240 claude -p --plugin-dir "$claude_plugin" --model haiku --effort low --output-format json "Use the Agent tool to spawn subagent_type kata:kata-agent with this brief: 'context: scoped. Reply with exactly: scoped-ok'. Then reply with only the subagent's reply text." 2>&1) &&
      printf '%s' "$out" | grep -q '"result":"scoped-ok"' &&
      printf '%s' "$out" | grep -q '"spawned":1,' &&
      printf '%s' "$out" | grep -q '"kata:kata-agent":1}'; then
      ok "smoke: Claude kata-agent scoped spawn replies"
    else
      printf '%s\n' "$out" | tail -c 600
      ng "smoke: Claude kata-agent scoped spawn replies"
    fi
    if out=$(cd "$smoke_cwd" && timeout 240 claude -p --plugin-dir "$claude_plugin" --model haiku --effort low --output-format json "Follow the kata arena skill for this design question only: choose a cache key format for a rate limiter. Spawn exactly 2 kata-agent subagents in parallel, one per candidate, each brief: 'context: scoped. Design only, do not implement. Propose a cache key format for a rate limiter (host, endpoint, window). Reply with your design in at most 3 lines.' Then read both replies, pick one, and reply with only: PICKED <first 10 words of the chosen design>" 2>&1) &&
      printf '%s' "$out" | grep -q '"result":"PICKED' &&
      printf '%s' "$out" | grep -q '"spawned":2,' &&
      printf '%s' "$out" | grep -q '"kata:kata-agent":2}'; then
      ok "smoke: Claude arena spawns 2 design candidates and picks one"
    else
      printf '%s\n' "$out" | tail -c 600
      ng "smoke: Claude arena spawns 2 design candidates and picks one"
    fi
  else
    skip "smoke: claude CLI not found (scoped spawn)"
    skip "smoke: claude CLI not found (arena candidates)"
  fi
else
  skip "smoke runs not requested (set KATA_SMOKE=1)"
fi

echo "PASS=$PASS FAIL=$FAIL SKIP=$SKIP"
[ "$FAIL" = 0 ]
