#!/usr/bin/env bash
# agent-delegation の「起動して結果を取り出す」のコード片 (to-codex.md・to-claude.md) を実際に走らせて確かめる。
# codex・claude・codex-model・秘密情報検査は偽物に差し替え、記録は一時の XDG_STATE_HOME に書かせる。
# 使い方: bash tests/agent-delegation-snippets.sh
set -u
root=$(cd "$(dirname "$0")/.." && pwd)
refs=$root/agent-shared/skills/agent-delegation/references
tmp=$(mktemp -d "${TMPDIR:-/tmp}/agent-delegation snippets.XXXXXX") || exit 1
trap 'rm -rf "$tmp"' EXIT
fail=0

# 見出しの直後の最初の sh ブロックを取り出し、WORK の行を環境変数 TEST_WORK に置き換える。
extract() { # file out
  awk '/^## 起動して結果を取り出す/ { want = 1; next }
       want && /^```sh/ { inside = 1; next }
       inside && /^```/ { exit }
       inside { print }' "$1" | sed 's|^WORK=.*|WORK=$TEST_WORK|' > "$2"
  [ -s "$2" ] || { echo "FAIL コード片を取り出せない: $1"; exit 1; }
}
extract "$refs/to-codex.md" "$tmp/to-codex.sh"
extract "$refs/to-claude.md" "$tmp/to-claude.sh"
extract "$refs/to-agy.md" "$tmp/to-agy.sh"

home=$tmp/home
mkdir -p "$home/.agent-shared/bin" "$home/.agent-shared/skills/agent-delegation" "$tmp/bin"
ln -s "$root/agent-shared/bin/agent-run-record.sh" "$home/.agent-shared/bin/agent-run-record.sh"
printf '#!/usr/bin/env bash\necho stub-model\n' > "$home/.agent-shared/bin/codex-model"
# 偽の秘密情報検査: prompt.md を --files-only で渡されなければ 2、STUB_LEAK=1 なら検出として 1。
printf '#!/usr/bin/env bash\n[ "$1" = --files-only ] && [ "$2" = "$TEST_WORK/prompt.md" ] || exit 2\nexit "${STUB_LEAK:-0}"\n' \
  > "$home/.agent-shared/bin/scan-agent-secrets.sh"
cp "$root/agent-shared/skills/agent-delegation/schema.json" "$home/.agent-shared/skills/agent-delegation/schema.json"
# 必要なコマンドが無ければ起動しない (jq だけを PATH から外した入れ物で確かめる)
# Windows の実行ファイルは隣の DLL を読むので、symlink では起動できない
mkdir -p "$tmp/nojq"
for tool in bash cat mkdir rmdir cp date dirname head tail printf tr sed awk grep env mktemp rm; do
  found=$(type -P "$tool") || { echo "FAIL $tool が PATH に無い"; exit 1; }
  printf '#!%s\nexec "%s" "$@"\n' "$BASH" "$found" > "$tmp/nojq/$tool"
  chmod +x "$tmp/nojq/$tool"
done
# 偽の codex: 起動の印を残し、-o の後ろへ STUB_OUT を書き、STUB_RC で終わる。
cat > "$tmp/bin/codex" <<'STUB'
#!/usr/bin/env bash
: > "$TEST_WORK/started"
while [ "$#" -gt 0 ]; do
  [ "$1" = -o ] && { shift; printf '%s\n' "$STUB_OUT" > "$1"; }
  shift
done
cat > "$TEST_WORK/received"
echo '{"type":"turn.completed"}'
exit "${STUB_RC:-0}"
STUB
# 偽の claude: 起動の印を残し、STUB_OUT を結果として出し、STUB_RC で終わる。
cat > "$tmp/bin/claude" <<'STUB'
#!/usr/bin/env bash
: > "$TEST_WORK/started"
cat > "$TEST_WORK/received"
printf '%s\n' "$STUB_OUT"
exit "${STUB_RC:-0}"
STUB
chmod +x "$home/.agent-shared/bin/codex-model" "$home/.agent-shared/bin/scan-agent-secrets.sh" "$tmp/bin/codex" "$tmp/bin/claude"
cat > "$tmp/bin/agy" <<'STUB'
#!/usr/bin/env bash
while [ "$#" -gt 0 ]; do
  if [ -n "${AGY_HELP_FILE:-}" ]; then
    awk -v flag="$1" '$1 == flag {found=1} END {exit !found}' "$AGY_HELP_FILE" || exit 3
  fi
  case "$1" in
    --input-format|--output-format) [ "$2" = stream-json ] || exit 4; shift ;;
    --mode) [ "$2" = plan ] || exit 4; shift ;;
    --json-schema) [ -f "$2" ] || exit 4; shift ;;
    --sandbox) sandbox=1 ;;
    --disable-slash-commands) ;;
    *) exit 4 ;;
  esac
  shift
done
[ "${sandbox:-}" = 1 ] || exit 4
# Windows の jq は出力の改行を CRLF に変えるので、base64 で受け渡す
jq -jes 'select(length == 1) | .[0] | select(.event == "user") | .message.content | @base64' > "$TEST_WORK/received.b64" || exit 3
base64 --decode < "$TEST_WORK/received.b64" > "$TEST_WORK/received" || exit 3
: > "$TEST_WORK/started"
echo '{"event":"init"}'
jq -cn --argjson result "$STUB_OUT" '{event:"result",result:$result}'
exit "${STUB_RC:-0}"
STUB
chmod +x "$tmp/bin/agy"
if command -v agy >/dev/null 2>&1; then
  export AGY_HELP_FILE="$tmp/agy-help"
  agy --help >"$AGY_HELP_FILE" 2>&1 || exit 1
else
  echo "manual: agy 自体の動作は、導入済みの端末でだけ確かめる"
fi

run() { # snippet workname [prompt] → 終了コードを出し、標準出力を $tmp/stdout、作業ディレクトリを $tmp/last に残す
  local case; case=$(mktemp -d "$tmp/case.XXXXXX")
  local work=$case/$2
  mkdir -p "$work" "$case/state"
  [ "${3:-prompt}" = noprompt ] || printf 'task\n' > "$work/prompt.md"
  if [ "${3:-}" = large ]; then
    awk 'BEGIN {for (i=0; i<32768; i++) print "multi-line task"}' > "$work/prompt.md"
  fi
  TEST_WORK=$work HOME=$home XDG_STATE_HOME=$case/state PATH=$tmp/bin:$PATH \
    bash "$tmp/$1" > "$tmp/stdout" 2> /dev/null
  echo $?
  printf '%s\n' "$work" > "$tmp/last"
}
again() { # 同じ作業ディレクトリで、もう一度コード片を走らせる
  local work; work=$(cat "$tmp/last")
  TEST_WORK=$work HOME=$home XDG_STATE_HOME=$tmp/again PATH=$tmp/bin:$PATH bash "$tmp/$1" > /dev/null 2>&1
  echo $?
}
started() { [ -e "$(cat "$tmp/last")/started" ] && echo started || echo absent; }
received() { cmp -s "$(cat "$tmp/last")/prompt.md" "$(cat "$tmp/last")/received" && echo same || echo differs; }
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: want=$2 got=$3"; fail=1; fi; }

export STUB_OUT='{"status":"done","summary":"ok","blockers":[]}'
check "to-codex: 結果の JSON を返して 0 で終わる" 0 "$(run to-codex.sh codex-delegate-abc123)"
check "to-codex: 結果の status を出力する" done "$(jq -r .status "$tmp/stdout" 2>/dev/null)"
check "to-codex: 検査した依頼文をそのまま codex に渡す" same "$(received)"
check "to-codex: 同じ作業ディレクトリでは二重に起動しない" 96 "$(again to-codex.sh)"
check "to-codex: 入力に秘密情報があれば 98 で終わる" 98 "$(STUB_LEAK=1 run to-codex.sh codex-delegate-def456)"
check "to-codex: 秘密情報で止めたときは codex を起動しない" absent "$(started)"
check "to-codex: 作業ディレクトリの名前が違えば触らない" 96 "$(run to-codex.sh other-dir)"
check "to-codex: prompt が無ければ起動しない" 96 "$(run to-codex.sh codex-delegate-ghi789 noprompt)"
check "to-codex: 終了コード 0 でも JSON が無ければ 97" 97 "$(STUB_OUT='not json' run to-codex.sh codex-delegate-jkl012)"
check "to-codex: codex の失敗の終了コードを返す" 3 "$(STUB_RC=3 run to-codex.sh codex-delegate-mno345)"
check "to-codex: done なのに blockers があれば 97" 97 "$(STUB_OUT='{"status":"done","summary":"ok","blockers":["x"]}' run to-codex.sh codex-delegate-pqr678)"
check "to-codex: 未完了なのに blockers が空なら 97" 97 "$(STUB_OUT='{"status":"partial","summary":"ok","blockers":[]}' run to-codex.sh codex-delegate-stu901)"
check "to-codex: 理由が空白だけなら 97" 97 "$(STUB_OUT='{"status":"blocked","summary":"ok","blockers":["   "]}' run to-codex.sh codex-delegate-yza567)"
check "to-codex: 未完了で理由があれば結果を返す" 0 "$(STUB_OUT='{"status":"blocked","summary":"ok","blockers":["need access"]}' run to-codex.sh codex-delegate-vwx234)"

work=$tmp/nojq-case/codex-delegate-bcd890; mkdir -p "$work"; printf 'task\n' > "$work/prompt.md"
TEST_WORK=$work HOME=$home PATH=$tmp/bin:$tmp/nojq bash "$tmp/to-codex.sh" > /dev/null 2>&1
check "to-codex: jq が無ければ起動しない" 1 "$?"
check "to-codex: jq が無いときは codex を起動しない" absent "$(test -e "$work/started" && echo started || echo absent)"

export STUB_OUT='{"is_error":false,"subtype":"success","structured_output":{"status":"done","summary":"ok","blockers":[]}}'
check "to-claude: 構造化された結果を返して 0 で終わる" 0 "$(run to-claude.sh claude-delegate-abc123)"
check "to-claude: 結果の status を出力する" done "$(jq -r .status "$tmp/stdout" 2>/dev/null)"
check "to-claude: 検査した依頼文をそのまま claude に渡す" same "$(received)"
check "to-claude: 同じ作業ディレクトリでは二重に起動しない" 96 "$(again to-claude.sh)"
check "to-claude: 入力に秘密情報があれば 98 で終わる" 98 "$(STUB_LEAK=1 run to-claude.sh claude-delegate-def456)"
check "to-claude: 秘密情報で止めたときは claude を起動しない" absent "$(started)"
check "to-claude: エラーの結果は 97 で終わる" 97 "$(STUB_OUT='{"is_error":true,"subtype":"error_max_turns"}' run to-claude.sh claude-delegate-ghi789)"
work=$tmp/nojq-case/claude-delegate-vwx234; mkdir -p "$work"; printf 'task\n' > "$work/prompt.md"
TEST_WORK=$work HOME=$home PATH=$tmp/bin:$tmp/nojq bash "$tmp/to-claude.sh" > /dev/null 2>&1
check "to-claude: jq が無ければ起動しない" 1 "$?"
check "to-claude: jq が無いときは claude を起動しない" absent "$(test -e "$work/started" && echo started || echo absent)"
check "to-claude: claude の失敗の終了コードを返す" 2 "$(STUB_RC=2 run to-claude.sh claude-delegate-jkl012)"
check "to-claude: done なのに blockers があれば 97" 97 "$(STUB_OUT='{"is_error":false,"subtype":"success","structured_output":{"status":"done","summary":"ok","blockers":["x"]}}' run to-claude.sh claude-delegate-mno345)"
check "to-claude: 理由が空白だけなら 97" 97 "$(STUB_OUT='{"is_error":false,"subtype":"success","structured_output":{"status":"partial","summary":"ok","blockers":[""]}}' run to-claude.sh claude-delegate-stu901)"
check "to-claude: 未完了なのに blockers が空なら 97" 97 "$(STUB_OUT='{"is_error":false,"subtype":"success","structured_output":{"status":"partial","summary":"ok","blockers":[]}}' run to-claude.sh claude-delegate-pqr678)"

export STUB_OUT='{"status":"SUCCESS","structured_output":{"status":"done","blockers":[]},"usage":{"input_tokens":12}}'
check "to-agy: sandbox 内で長い依頼文を標準入力で渡す" 0 "$(run to-agy.sh agy-delegate-abc123 large)"
check "to-agy: 改行を含む入力が最後まで一致する" same "$(received)"
check "to-agy: 構造化結果を返す" done "$(jq -r .status "$tmp/stdout")"
work=$(cat "$tmp/last")
jq -e '.provider == "agy" and .task_status == "done" and .usage.input_tokens == 12' "$work/../state/agent-runs"/run-* >/dev/null || fail=1
check "to-agy: 検出時は送らない" 98 "$(STUB_LEAK=1 run to-agy.sh agy-delegate-def456)"
check "to-agy: 検出後は起動しない" absent "$(started)"
check "to-agy: 失敗した応答を採用しない" 97 "$(STUB_OUT='{"status":"ERROR"}' run to-agy.sh agy-delegate-ghi789)"
exit $fail
