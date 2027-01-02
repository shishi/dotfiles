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
skip() { SKIP=$((SKIP + 1)); echo "manual: $1"; }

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
  diff -qr -x node_modules "$tmp/a" "$KATA/dist" >/dev/null 2>&1; then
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

if grep -rI "poteto" "$KATA/dist/"{claude,codex,antigravity,opencode} --exclude-dir=harness --exclude=LICENSE >/dev/null 2>&1; then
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

# validate の負例は、検証済みの生成物に一つずつ異常を入れる。
check "validate accepts the unmodified generated fixture" node "$KATA/scripts/validate.mjs" --dist-root "$tmp/a"
for mut in interrogate marketplace toml pycache antigravity-workflow opencode-workflow; do
  mkdir -p "$tmp/bad-$mut"
  cp -R "$tmp/a/." "$tmp/bad-$mut/"
  case "$mut" in
    interrogate)
      printf '\ninterrogate\n' >>"$tmp/bad-$mut/claude/skills/kata-mode/SKILL.md"
      expected='claude: skills/kata-mode/SKILL.md: interrogate remains'
      ;;
    marketplace)
      python3 -c "import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['name']='wrong-name'; json.dump(d, open(p,'w'))" "$tmp/bad-$mut/codex/.agents/plugins/marketplace.json"
      expected='codex marketplace name'
      ;;
    toml)
      printf '\ngarbage [[[\n' >>"$tmp/bad-$mut/codex/agents/kata-agent.toml"
      expected='codex agent TOML does not parse'
      ;;
    pycache)
      mkdir -p "$tmp/bad-$mut/claude/tools/__pycache__"
      printf 'x' >"$tmp/bad-$mut/claude/tools/__pycache__/kata-usage.cpython-314.pyc"
      expected='claude: cache files must not ship in dist'
      ;;
    antigravity-workflow|opencode-workflow)
      rm "$tmp/bad-$mut/${mut%-workflow}/docs/harness/workflow.md"
      expected="${mut%-workflow}: docs/harness/workflow.md missing or differs"
      ;;
  esac
  if out=$(node "$KATA/scripts/validate.mjs" --dist-root "$tmp/bad-$mut" 2>&1) ||
    ! grep -Fq "$expected" <<<"$out"; then
    printf '%s\n' "$out"
    ng "validate rejects a dist with $mut corruption"
  else
    ok "validate rejects a dist with $mut corruption"
  fi
done

# sync の分類: 実 inventory を渡し、新しい Skill は未分類、適応対象は classified、除外対象は excludedChanged と断言する。
# Git Bash は引数のパスだけを Windows の形へ変えるので、コードには埋め込まない。
# 第 1 引数を sync.mjs にすると、同期の本体が動く。
if classify_out=$(node --input-type=module -e "
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [, inventoryPath, syncPath] = process.argv;
const { classifyPaths } = await import(pathToFileURL(syncPath).href);
const inventory = JSON.parse(readFileSync(inventoryPath, 'utf8'));
console.log(JSON.stringify(classifyPaths([
  'pstack/skills/brand-new/SKILL.md',
  'pstack/skills/arena/SKILL.md',
  'pstack/automations/benny/README.md',
], inventory)));
" "$KATA/inventory.json" "$KATA/scripts/sync.mjs" 2>&1) && printf '%s' "$classify_out" | python3 -c "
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

ts_runner=(node)
if node -e 'process.exit(!process.features.typescript && process.allowedNodeEnvironmentFlags.has("--experimental-strip-types") ? 0 : 1)'; then
  ts_runner+=(--experimental-strip-types)
fi
for variant in "$REPO/agent-shared/pstack" "$claude_plugin" "$codex_plugin"; do
  for suite in messages chart; do
    check "statechart $suite uses pinned fixtures in ${variant#"$REPO"/}" \
      "${ts_runner[@]}" "$variant/skills/statechart/scripts/test/$suite.test.ts"
  done
done

for role in kata-agent comment-sicko; do
  check "Codex keeps $role only in the inactive distribution" test ! -e "$REPO/codex/agents/$role.toml"
done
check "the previous plugins are absent from active settings" python3 - "$REPO" <<'PYTHON'
import json, pathlib, sys, tomllib
root = pathlib.Path(sys.argv[1])
codex = tomllib.loads((root / "codex/config.toml").read_text(encoding="utf8"))
claude = json.loads((root / "claude/settings.json").read_text(encoding="utf8"))
assert "kata@kata-codex" not in codex["plugins"]
assert "kata@kata-local" not in claude["enabledPlugins"]
assert "kata-local" not in claude["extraKnownMarketplaces"]
PYTHON

# 既存の pstack 生成器を壊していないこと。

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

codex_test_home="$tmp/codex-home"
codex_installed=0
if command -v codex >/dev/null 2>&1; then
  mkdir -p "$codex_test_home/agents"
  cp "$KATA/dist/codex/agents/kata-agent.toml" "$codex_test_home/agents/"
  if out=$(env CODEX_HOME="$codex_test_home" bash "$REPO/agent-shared/bin/kata-codex-install.sh" 2>&1) &&
    env CODEX_HOME="$codex_test_home" codex plugin list 2>&1 | grep -q "kata@kata-codex"; then
    codex_installed=1
    ok "codex's normal marketplace installer registers kata"
  else
    printf '%s\n' "$out"
    ng "codex's normal marketplace installer registers kata"
  fi
else
  skip "codex CLI not found"
fi

if [ "${KATA_SMOKE:-}" = 1 ]; then
  if ! command -v codex >/dev/null 2>&1; then
    skip "smoke: codex CLI not found"
  elif [ "$codex_installed" != 1 ]; then
    ng "smoke: Codex marketplace installation failed"
  else
    codex_smoke_home="${KATA_CODEX_SMOKE_HOME:-$codex_test_home}"
    if auth=$(env CODEX_HOME="$codex_smoke_home" codex login status 2>&1); then
      if ! env CODEX_HOME="$codex_smoke_home" codex plugin list 2>&1 | grep -q "kata@kata-codex" ||
        ! cmp -s "$codex_smoke_home/agents/kata-agent.toml" "$KATA/dist/codex/agents/kata-agent.toml"; then
        ng "smoke: authenticated Codex home needs the installed kata plugin and generated kata-agent"
      elif ! sol=$(env CODEX_HOME="$codex_smoke_home" "$REPO/agent-shared/bin/codex-model" sol); then
        ng "smoke: Codex could not resolve Sol"
      else
        smoke_cwd="$tmp/smoke-cwd"
        mkdir -p "$smoke_cwd"
        touch "$tmp/codex-smoke.started"
        if env CODEX_HOME="$codex_smoke_home" bash "$REPO/tests/agent-evals/lib/timeout.sh" 180 codex exec --skip-git-repo-check \
          --json -C "$smoke_cwd" -s read-only -m "$sol" \
          -o "$tmp/codex-smoke.last" \
          'Open the installed $kata:kata-mode skill. Spawn exactly one kata-agent using the native agent tool. Give the child a scoped brief with the absolute path of the installed kata-mode skill and ask it to reply exactly kata-codex-smoke-ok. Wait for that child and relay only its reply.' \
          >"$tmp/codex-smoke.jsonl" 2>"$tmp/codex-smoke.stderr"; then
          thread=$(jq -er 'select(.type == "thread.started") | .thread_id' "$tmp/codex-smoke.jsonl")
          if [ "$(cat "$tmp/codex-smoke.last")" = kata-codex-smoke-ok ] &&
            [ -n "$thread" ] &&
            [ "$(find "$codex_smoke_home/sessions" -type f -name 'rollout-*.jsonl' -newer "$tmp/codex-smoke.started" -print0 |
              while IFS= read -r -d '' rollout; do
                head -n 1 "$rollout" | jq -r --arg parent "$thread" '
                  .payload.source | objects | .subagent.thread_spawn | select(.parent_thread_id == $parent) | .agent_role
                '
              done)" = kata-agent ]; then
            ok "smoke: installed Codex kata runs a dedicated child on Sol"
          else
            ng "smoke: Codex did not return the expected reply and one kata-agent child record"
          fi
        else
          tail -c 1000 "$tmp/codex-smoke.stderr"
          ng "smoke: Codex exec failed after the plugin and login checks"
        fi
      fi
    elif printf '%s\n' "$auth" | grep -Fxq "Not logged in"; then
      skip "smoke: Codex login status reports no credentials"
    else
      printf '%s\n' "$auth"
      ng "smoke: Codex login status failed"
    fi
  fi
fi

# 任意実行のスモーク (KATA_SMOKE=1 のときだけ。quota を使うため既定では走らない)。
# 断言は親の最終文だけでなく起動統計 (spawned 件数と型) まで見る。
if [ "${KATA_SMOKE:-}" = 1 ]; then
  if command -v claude >/dev/null 2>&1; then
    smoke_cwd="$tmp/smoke-cwd"
    mkdir -p "$smoke_cwd"
    if out=$(cd "$smoke_cwd" && AGENT_DELEGATED_SESSION=1 bash "$REPO/tests/agent-evals/lib/timeout.sh" 240 claude -p --plugin-dir "$claude_plugin" --model sonnet --effort low --output-format json "Use the Agent tool to spawn subagent_type kata:kata-agent with this brief: 'context: scoped. Reply with exactly: scoped-ok'. Then reply with only the subagent's reply text." 2>&1) &&
      printf '%s' "$out" | grep -q '"result":"scoped-ok"' &&
      printf '%s' "$out" | grep -q '"spawned":1,' &&
      printf '%s' "$out" | grep -q '"kata:kata-agent":1}'; then
      ok "smoke: Claude kata-agent scoped spawn replies"
    else
      printf '%s\n' "$out" | tail -c 600
      ng "smoke: Claude kata-agent scoped spawn replies"
    fi
  else
    skip "smoke: claude CLI not found (scoped spawn)"
  fi
else
  echo "manual: smoke runs use model quota (set KATA_SMOKE=1)"
fi

echo "PASS=$PASS FAIL=$FAIL SKIP=$SKIP"
[ "$FAIL" = 0 ]
