#!/usr/bin/env bash
# どの repo でも、エージェント (Claude Code・Codex・Antigravity) が作る commit の件名を git-commit skill の形式に合わせる。
# 個人の git 設定の hook (hook.agent-commit-msg) から commit-msg として呼ばれる。利用者が手で作る commit は止めない。
# エージェントのシェル実行やエージェントが開いた端末は環境変数を引き継ぐので検査する。
set -eu
[ -n "${CLAUDECODE:-}${CODEX_THREAD_ID:-}${ANTIGRAVITY_AGENT:-}${ANTIGRAVITY_CONVERSATION_ID:-}" ] || exit 0
# 個人記憶の repo への保存は検査しない (利用者の指定)。場所は記憶の仕組みと同じ方法で求める。
# 記憶 repo の別 worktree も外すため、Git の共通ディレクトリで比べる。
memory=$(bash "$(dirname "$0")/resolve-memory-dir.sh" 2>/dev/null || :)
if [ -n "$memory" ] && [ -d "$memory" ]; then
  # hook には GIT_DIR などが渡るので、外してから記憶 repo を調べる (外さないと今の repo を返す)
  memory_common=$(unset $(git rev-parse --local-env-vars); git -C "$memory" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || :)
  here_common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || :)
  if [ -n "$memory_common" ] && [ -n "$here_common" ] &&
    [ "$(cd "$memory_common" && pwd -P)" = "$(cd "$here_common" && pwd -P)" ]; then
    exit 0
  fi
fi

# エージェントは -F・-m で渡すので、Git は # で始まる行も件名として残す。最初の空でない行を件名とする。
subject=$(tr -d '\r' < "$1" | sed -n '/[^[:space:]]/{p;q;}')
fail() {
  printf 'agent commit-msg: %s\n  subject: %s\n' "$1" "$subject" >&2
  exit 1
}

# cherry-pick・revert の途中の commit は、元の commit の件名を引き継ぐので検査しない。
for state in CHERRY_PICK_HEAD REVERT_HEAD; do
  ! git rev-parse -q --verify "$state" >/dev/null || exit 0
done
case $subject in
  'Revert "'* | 'Reapply "'* | 'fixup! '* | 'squash! '* | 'amend! '*) exit 0 ;;
  'Merge '*) git rev-parse -q --verify MERGE_HEAD >/dev/null && exit 0 ;;
esac
printf '%s\n' "$subject" | grep -Eq '^[a-z]+(\([^()]+\))?!?: [^ ]' ||
  fail 'use a Conventional Commit subject such as "fix(scope): reason".'
if printf '%s\n' "$subject" | grep -Eq '^[a-z]+(\([^()]+\))?!: '; then
  printf '%s\n' "$subject" | grep -Eq '^(feat|fix)(\([^()]+\))?!: ' ||
    fail 'only feat! and fix! may mark a breaking change; recategorize a behavior change as feat or fix.'
fi
# 文字数は文字単位で数える (日本語の件名も 1 文字を 1 と数える)。ロケール名は端末ごとに違うので Python で数える。
# 引数ではなく標準入力で渡す (Windows の MSYS が引数をパスとして書き換えることがあるため)。
# Python 3 が無い端末では、UTF-8 のロケールで wc -m を使う。どちらも無ければ長さだけ検査しない。
length=
if command -v python3 >/dev/null 2>&1; then
  length=$(printf '%s' "$subject" | python3 -c 'import sys; print(len(sys.stdin.buffer.read().decode("utf-8", "replace")))' 2>/dev/null || :)
fi
if [ -z "$length" ]; then
  for locale in C.UTF-8 en_US.UTF-8 UTF-8; do
    count=$(printf '%s' "$subject" | LC_ALL=$locale wc -m 2>/dev/null | tr -d ' ' || :)
    [ -z "$count" ] || [ "$(printf 'あ' | LC_ALL=$locale wc -m 2>/dev/null | tr -d ' ')" != 1 ] || { length=$count; break; }
  done
fi
if [ -z "$length" ]; then
  echo 'agent commit-msg: neither Python 3 nor a UTF-8 locale is available; the subject length was not checked.' >&2
elif [ "$length" -ge 50 ]; then
  fail "keep the subject under 50 characters (now $length)."
fi
