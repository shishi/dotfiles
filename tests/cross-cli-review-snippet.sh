#!/usr/bin/env bash
# cross-cli-review (Codex から Claude へのレビュー) の「起動して結果を受け取る」のコード片を、偽の claude で走らせて確かめる。
# 使い方: bash tests/cross-cli-review-snippet.sh
set -u
root=$(cd "$(dirname "$0")/.." && pwd)
skill=$root/agent-shared/skills/cross-cli-review/SKILL.md
tmp=$(mktemp -d "${TMPDIR:-/tmp}/cross-cli-review snippet.XXXXXX") || exit 1
trap 'rm -rf "$tmp"' EXIT
fail=0

awk '/^### 起動して結果を受け取る/ { want = 1; next }
     want && /^```sh/ { inside = 1; next }
     inside && /^```/ { exit }
     inside { print }' "$skill" > "$tmp/snippet"
[ -s "$tmp/snippet" ] || { echo "FAIL コード片を取り出せない"; exit 1; }

home=$tmp/home
mkdir -p "$home/.agent-shared/bin" "$tmp/bin"
ln -s "$root/agent-shared/bin/agent-run-record.sh" "$home/.agent-shared/bin/agent-run-record.sh"
# 偽の秘密情報検査: 入力ファイルを --files-only で渡されなければ 2、STUB_LEAK=1 なら検出として 1。
printf '#!/usr/bin/env bash\n[ "$1" = --files-only ] && [ "$2" = "$REVIEW_INPUT" ] || exit 2\nexit "${STUB_LEAK:-0}"\n' \
  > "$home/.agent-shared/bin/scan-agent-secrets.sh"
# 偽の claude: 起動の印と受け取った入力を残し、ストリームの最後に result を出して STUB_RC で終わる。
cat > "$tmp/bin/claude" <<'STUB'
#!/usr/bin/env bash
: > "$REVIEW_INPUT.started"
case " $* " in *" --output-format stream-json "*) ;; *) exit 64 ;; esac
case " $* " in *" --tools Read,Grep,Glob "*) ;; *) exit 65 ;; esac
cat > "$REVIEW_INPUT.received"
echo '{"type":"system","subtype":"init"}'
echo '{"type":"result","subtype":"success","is_error":false,"result":"途中の結果"}'
echo '{"type":"result","subtype":"success","is_error":false,"result":"レビュー本文"}'
exit "${STUB_RC:-0}"
STUB
chmod +x "$home/.agent-shared/bin/scan-agent-secrets.sh" "$tmp/bin/claude"

run() { # 終了コードを出す。作業の場所を $tmp/last に残す
  local dir; dir=$(mktemp -d "$tmp/case.XXXXXX")
  printf 'review this\n' > "$dir/input"
  REVIEW_INPUT=$dir/input REVIEW_STREAM=$dir/stream REVIEW_OUTPUT=$dir/out \
    HOME=$home XDG_STATE_HOME=$dir/state PATH=$tmp/bin:$PATH bash "$tmp/snippet" > /dev/null 2>&1
  echo $?
  printf '%s\n' "$dir" > "$tmp/last"
}
last() { cat "$tmp/last"; }
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: want=$2 got=$3"; fail=1; fi; }

check "成功したら 0 で終わる" 0 "$(run)"
check "最後の result を REVIEW_OUTPUT に残す" レビュー本文 "$(jq -r .result "$(last)/out" 2>/dev/null)"
check "検査した入力をそのまま claude に渡す" same "$(cmp -s "$(last)/input" "$(last)/input.received" && echo same || echo differs)"
check "入力に秘密情報があれば 98 で終わる" 98 "$(STUB_LEAK=1 run)"
check "秘密情報で止めたときは claude を起動しない" absent "$(test -e "$(last)/input.started" && echo started || echo absent)"
check "claude の失敗の終了コードを返す" 2 "$(STUB_RC=2 run)"

exit $fail
