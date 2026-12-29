#!/usr/bin/env bash
# apply-action-policy --codex が、独自ポリシーの有効・無効に応じて config.toml を更新することを確かめる。
# 使い方: bash tests/apply-action-policy.sh
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/.." && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/apply-action-policy-test.XXXXXX") || exit 1
tmp=$(cd -P "$tmp" && pwd) || exit 1
trap 'rm -rf "$tmp"' EXIT
fail=0

ok() { echo "ok   $1"; }
ng() { echo "FAIL $1"; fail=1; }

work="$tmp/dotfiles"
mkdir -p "$work/agent-shared/bin" "$work/agent-shared/policy" "$work/codex" \
  "$work/claude" "$tmp/fakebin"
cp "$repo/agent-shared/bin/apply-action-policy" "$work/agent-shared/bin/"
cat >"$work/agent-shared/policy/action-policy.json" <<'EOF'
{"enabled": true, "codex_custom_policy": true, "drop_default_allow": [], "rules": [
  {"section": "environment", "text": "Env A"},
  {"section": "soft_deny", "text": "Block A"},
  {"section": "allow", "text": "Allow A"}
]}
EOF
cat >"$work/codex/config.toml" <<'EOF'
model_reasoning_effort = "high"

[auto_review]
policy = '''
OLD BUILTIN

# User-specific rules
'''
timeout_ms = 120000

[agents]
enabled = true
EOF
cat >"$tmp/catalog.json" <<'EOF'
{"models": [
  {"slug": "codex-auto-review", "model_messages": {"auto_review": {"policy": "BUILTIN v2\n"}}},
  {"slug": "other", "model_messages": {"auto_review": null}}
]}
EOF
# Windows の Python は拡張子の無いスクリプトを起動できないため、npm の CLI と同じ .cmd の入口を添える
fake_command() {
  chmod +x "$tmp/fakebin/$1"
  case "$(uname -s)" in
    MINGW* | MSYS*) printf '@"%s" "%%~dp0%s" %%*\r\n' "$(cygpath -w "$BASH")" "$1" >"$tmp/fakebin/$1.cmd" ;;
  esac
}
cat >"$tmp/fakebin/codex" <<'EOF'
#!/usr/bin/env bash
[ "$*" = "debug models" ] && [ -f "$FAKE_CATALOG" ] && exec cat "$FAKE_CATALOG"
exit 1
EOF
fake_command codex

run_codex() {
  PATH="$tmp/fakebin:$PATH" FAKE_CATALOG="$1" \
    python3 "$work/agent-shared/bin/apply-action-policy" --codex </dev/null >"$tmp/stdout" 2>"$tmp/stderr"
}
config_value() { # TOML のキーを点区切りで受け取り、末尾の改行も比べられるよう Python の repr で出す
  python3 -c 'import sys, tomllib
v = tomllib.load(open(sys.argv[1], "rb"))
for k in sys.argv[2].split("."): v = v[k]
print(repr(v), end="")' "$work/codex/config.toml" "$1"
}
mtime() { python3 -c 'import os, sys; print(os.stat(sys.argv[1]).st_mtime_ns)' "$work/codex/config.toml"; }

expected="'BUILTIN v2\\n\\n## User-specific rules\\n\\n### Environment\\n\\n- Env A\\n\\n### Block unless the user authorized this exact action\\n\\n- Block A\\n\\n### Allow\\n\\n- Allow A\\n'"

run_codex "$tmp/catalog.json"; rc=$?
if [ "$rc" -eq 0 ] && [ "$(config_value auto_review.policy)" = "$expected" ]; then
  ok "古い組み込みの方針を新しい方針と規則で書き直す"
else
  ng "古い組み込みの方針を新しい方針と規則で書き直す (rc=$rc, stderr: $(cat "$tmp/stderr"))"
fi
[ "$(config_value agents.enabled)" = True ] && ok "ほかの表を残す" || ng "ほかの表を残す"
[ "$(config_value auto_review.timeout_ms)" = 120000 ] && ok "[auto_review] のほかのキーを残す" || ng "[auto_review] のほかのキーを残す"
[ ! -s "$tmp/stdout" ] && ok "書き直しても標準出力に何も出さない" || ng "書き直しても標準出力に何も出さない"

before=$(mtime)
run_codex "$tmp/catalog.json"; rc=$?
if [ "$rc" -eq 0 ] && [ "$(mtime)" = "$before" ] && [ ! -s "$tmp/stdout" ]; then
  ok "方針が同じなら config.toml に書かない"
else
  ng "方針が同じなら config.toml に書かない (rc=$rc)"
fi

cp "$work/codex/config.toml" "$tmp/config.with-policy"
run_codex "$tmp/missing.json"; rc=$?
if [ "$rc" -ne 0 ] && cmp -s "$tmp/config.with-policy" "$work/codex/config.toml" && [ ! -s "$tmp/stdout" ]; then
  ok "方針を取れなければ何も書かずエラー終了する"
else
  ng "方針を取れなければ何も書かずエラー終了する (rc=$rc)"
fi

python3 - "$work/agent-shared/policy/action-policy.json" "$work/codex/config.toml" <<'PY'
import json, pathlib, sys

path = pathlib.Path(sys.argv[1])
policy = json.loads(path.read_text())
policy["codex_custom_policy"] = False
path.write_text(json.dumps(policy))

config = pathlib.Path(sys.argv[2])
config.write_text(config.read_text().replace("[auto_review]", "[auto_review] # Local review settings"))
PY
cp "$work/codex/config.toml" "$tmp/config.with-policy"
run_codex "$tmp/missing.json"
if python3 - "$work/codex/config.toml" <<'PY'
import pathlib, sys, tomllib

path = pathlib.Path(sys.argv[1])
assert tomllib.loads(path.read_text()) == {
    "model_reasoning_effort": "high",
    "auto_review": {"timeout_ms": 120000},
    "agents": {"enabled": True},
}
PY
then
  ok "無効なら独自ポリシーだけを外す"
else
  ng "無効なら独自ポリシーだけを外す"
fi

before=$(mtime)
run_codex "$tmp/catalog.json"
if [ "$(mtime)" = "$before" ] && [ ! -s "$tmp/stdout" ] && [ ! -s "$tmp/stderr" ]; then
  ok "再実行しても独自ポリシーを再適用しない"
else
  ng "再実行しても独自ポリシーを再適用しない"
fi

python3 - "$work/agent-shared/policy/action-policy.json" <<'PY'
import json, pathlib, sys

path = pathlib.Path(sys.argv[1])
policy = json.loads(path.read_text())
policy.update(enabled=False, codex_custom_policy=True)
path.write_text(json.dumps(policy))
PY
cp "$work/codex/config.toml" "$tmp/config.before"

cat >"$tmp/fakebin/claude" <<'EOF'
#!/usr/bin/env bash
exit 1
EOF
fake_command claude

printf '%s\n' '{"autoMode":{"allow":["Extra rule"]},"permissions":{"defaultMode":"auto"}}' >"$work/claude/settings.json"
cp "$tmp/config.with-policy" "$work/codex/config.toml"
if PATH="$tmp/fakebin:$PATH" FAKE_CATALOG="$tmp/catalog.json" python3 "$work/agent-shared/bin/apply-action-policy" && \
    python3 -c 'import json, sys; assert json.load(open(sys.argv[1])) == {"permissions": {"defaultMode": "auto"}}' "$work/claude/settings.json" && \
    cmp -s "$tmp/config.before" "$work/codex/config.toml"; then
  ok "一時停止中の手動適用で両 CLI が組み込みポリシーに戻る"
else
  ng "一時停止中の手動適用で両 CLI が組み込みポリシーに戻る"
fi

exit "$fail"
