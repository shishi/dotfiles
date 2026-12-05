#!/bin/sh
# どの repo でも、エージェント (Claude Code・Codex) が作る commit の、stage した Markdown の追加した行を
# writing-prose の日本語の表記の決まりで検査する。個人の git 設定の hook (hook.agent-pre-commit) から呼ばれる。
# 利用者が手で作る commit は止めない。
set -eu
[ -n "${CLAUDECODE:-}${CODEX_THREAD_ID:-}" ] || exit 0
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
# Markdown を stage していなければ何もしない。検査が要るときだけ Python 3.8 以上を探す。
git diff --cached --quiet --diff-filter=AMR -- '*.md' && exit 0
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' 2>/dev/null; then
  exec python3 "$(dirname "$0")/agent-prose-lint.py"
fi
echo 'agent pre-commit: Python 3.8 or later is not available, so the staged Markdown cannot be checked.' >&2
exit 1
