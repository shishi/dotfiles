#!/usr/bin/env bash
# どの repo でも、エージェント (Claude Code・Codex・Antigravity) が作る commit の、stage した Markdown の追加した行を
# writing-prose の日本語の表記の決まりで検査する。個人の git 設定の hook (hook.agent-pre-commit) から呼ばれる。
# 利用者が手で作る commit は止めない。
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
# merge・cherry-pick・revert の途中の commit は、取り込んだ他人の変更を含むので検査しない。
for state in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do
  ! git rev-parse -q --verify "$state" >/dev/null || exit 0
done
# Rust の rules (no-mod-rs): Cargo の repo に mod.rs を新しく作らない。foo.rs を foo/mod.rs へ移すのも作るのと同じ。
# 既存の mod.rs の変更と、mod.rs のままの改名は止めない。
# tests・benches・examples の共通部品 (tests/common/mod.rs など、Cargo の公式な書き方) と vendor は除く。
new_mod_rs=$(git -c core.quotePath=false diff --cached --name-status -z --diff-filter=AR -M | tr '\0' '\n' |
  awk '/^A/ { getline path; print path; next }
       /^R/ { getline old; getline path; if (old !~ /(^|\/)mod\.rs$/) print path }' |
  grep -E '(^|/)mod\.rs$' |
  grep -Ev '(^|/)(tests|benches|examples)/[^/]+/mod\.rs$|(^|/)vendor/' || :)
if [ -n "$new_mod_rs" ] && git ls-files -- Cargo.toml '*/Cargo.toml' | grep -q .; then
  printf '%s\n' "$new_mod_rs" >&2
  echo 'agent pre-commit: name the module file after the module (foo.rs next to foo/) instead of adding mod.rs.' >&2
  exit 1
fi

# Markdown を stage していなければ何もしない (ADR を消すだけの commit も残ったリンクを確かめる)。検査が要るときだけ Python 3.8 以上を探す。
git diff --cached --quiet --diff-filter=AMRD -- '*.md' && exit 0
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
  status=0
  python3 "$(dirname "$0")/agent-prose-lint.py" || status=1
  python3 "$(dirname "$0")/agent-adr-links.py" || status=1
  exit "$status"
fi
echo 'agent pre-commit: Python 3.8 or later is not available, so the staged Markdown cannot be checked.' >&2
exit 1
