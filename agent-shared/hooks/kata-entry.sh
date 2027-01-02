#!/usr/bin/env bash
set -u
event=$(cat) || exit 0
[ $# -gt 0 ] || exit 0
[ "${2:-}" != 2 ] || exit 0

# 委譲された子は受け取った範囲だけを進める。司令塔向けの入口を渡すと、計画や再委譲を始めてしまう。
[ "${AGENT_DELEGATED_SESSION:-}" = 1 ] && exit 0
case ${T3CODE_THREAD_ID:-} in thread:delegated-task:*) exit 0 ;; esac

if [ -n "$event" ] && jq -e '.agent_id // empty' <<<"$event" >/dev/null; then exit 0; fi
if [ -n "${AGENT_RECOVERY_FILE:-}" ]; then
  . "$(dirname "${BASH_SOURCE[0]}")/lib/task-monitor-common.sh"
  tm_link_session "$event"
fi
case $1 in
  claude | opencode | antigravity | codex) ;;
  *) exit 1 ;;
esac
# hooks は symlink で配備されるので、実体の場所から kata を探す。
# Git Bash は C:/ 形式のパスにある .. を symlink の解決前に畳むため、移動を 2 回に分ける。
dir="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && cd .. && pwd)/skills/kata"
shown=$dir
command -v cygpath >/dev/null 2>&1 && shown=$(cygpath -m "$dir")
if [ ! -r "$dir/SKILL.md" ]; then
  echo "kata の手順書 $shown/SKILL.md を読めませんでした。作業前に共有 skill の kata を確認してください。"
  exit 0
fi

echo "この会話では、次の kata を毎回の依頼に適用してください。本文の相対リンクの基準: $shown"
echo '<kata-mode part="all">'
awk 'n >= 2 { print; next } /^---\r?$/ { n++ }' "$dir/SKILL.md"
echo '</kata-mode>'
