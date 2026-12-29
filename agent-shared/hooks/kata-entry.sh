#!/usr/bin/env bash
# kata の入口 (kata-mode) の本文を、会話の開始時と圧縮の直後に渡す。
# 使い方: kata-entry.sh claude 1|2 、kata-entry.sh codex|opencode|antigravity
# kata-mode は手動起動専用で skill の一覧に出ないため、開くよう促すだけでは読まれない会話が残る。
# 引数のない旧登録を持つセッションには何も出さない。
set -u
event=$(cat) || exit 0
[ $# -gt 0 ] || exit 0

# 委譲された子は受け取った範囲だけを進める。司令塔向けの入口を渡すと、計画や再委譲を始めてしまう。
[ "${AGENT_DELEGATED_SESSION:-}" = 1 ] && exit 0
case ${T3CODE_THREAD_ID:-} in thread:delegated-task:*) exit 0 ;; esac

agent=$1 part=${2:-}
if [ -n "${AGENT_RECOVERY_FILE:-}" ]; then
  . "$(dirname "${BASH_SOURCE[0]}")/lib/task-monitor-common.sh"
  tm_link_session "$event"
fi
case $agent in
  claude | opencode | antigravity) tree=$agent ;;
  codex) tree=codex/plugins/kata ;;
  *) exit 1 ;;
esac
# hooks は symlink で配備されるので、実体の場所から kata を探す。
# Git Bash は C:/ 形式のパスにある .. を symlink の解決前に畳むため、移動を 2 回に分ける。
dist="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && cd .. && pwd)/kata/dist"
dir="$dist/$tree/skills/kata-mode"
# Windows では、Git Bash 以外のツールも開ける形のパスを伝える。
shown=$dir
command -v cygpath >/dev/null 2>&1 && shown=$(cygpath -m "$dir")
if [ ! -r "$dir/SKILL.md" ]; then
  echo "kata の入口 $shown/SKILL.md を読めませんでした。作業の前に利用者へ伝え、使用中の kata プラグインから kata-mode の SKILL.md を探して読んでください。"
  exit 0
fi

# Claude Code は追加コンテキストが 1 万文字を超えると先頭だけを渡すので、行の境目で二つに分ける。
# 文字数はバイト数以下なので、バイト数で数えれば上限を超えない。
emit() {
  LC_ALL=C awk -v part="$part" -v limit=8500 '
    n < 2 { if ($0 ~ /^---\r?$/) n++; next }
    { size += length($0) + 1; if (part == "" || (part == 1) == (size <= limit)) print }
  ' "$dir/SKILL.md"
}

if [ "$part" = 2 ]; then
  echo "kata の入口の続き (2/2)。1/2 と合わせて一つの手順書として読んでください。"
else
  [ "$part" = 1 ] && echo "この手順書は 2 回に分けて届きます (1/2)。"
  cat <<MSG
これは kata の入口 (kata-mode) の本文です。この会話では kata を開いた状態として扱い、kata-mode は開き直さないでください。別のエージェントから担当範囲を渡された子は、この本文に従わず、渡された範囲だけを進めてください。それ以外の会話では、依頼を受けたら回答や作業より先に次を行ってください。
1. 本文が指す読み替え表を、会話で一度だけ読む。
2. 依頼に合う playbook を Playbooks の節から選び、その playbooks/<名前>.md を読む。即答できる問いや、合うものがない小さな依頼では選ばなくてよい。
3. playbook の手順に従って進める。共通指示と本人の指定が kata と食い違うときは、共通指示と本人の指定に従う。
本文の相対リンクの基準: $shown
MSG
fi
echo "<kata-mode part=\"${part:-all}\">"
emit
echo "</kata-mode>"
