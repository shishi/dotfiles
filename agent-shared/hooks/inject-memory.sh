#!/usr/bin/env bash
# SessionStart は索引・CORE・プロジェクト、UserPromptSubmit は索引と検索候補を渡す。
# Claude の SessionStart は core と project に分ける。索引は project の出力に収まれば起動時に渡す。
# 既に信頼された hook の第 1 引数は読み飛ばす。
set -u
case "${1:-}" in */memory|*\\memory) shift ;; esac
mode="${1:-startup}"
case "$mode" in
  search) [ "$#" -gt 1 ] && [ -n "$2" ] || { echo "検索語を指定してください。" >&2; exit 2; } ;;
  startup|core|project|lookup|slug|history-projects) ;;
  *) exit 2 ;;
esac
manual=false
if [[ "$mode" == search || "$mode" == lookup ]] && [ "$#" -gt 1 ]; then manual=true; fi
unset input
state="$HOME/.local/state/agent-memory"
if [[ "$mode" == startup || "$mode" == core || "$mode" == project ]] && [ -n "${AGENT_RECOVERY_FILE:-}" ]; then
  . "$(dirname "${BASH_SOURCE[0]}")/lib/task-monitor-common.sh"
  input=$(cat)
  tm_link_session "$input"
fi
if [[ "$mode" != slug && "$mode" != history-projects &&
      ! -e "$state/personal.active" && ! -L "$state/personal.active" &&
      ! -e "$state/personal.sqlite3" && ! -L "$state/personal.sqlite3" ]] &&
    ! compgen -G "$state/personal.sqlite3-*" >/dev/null; then
  if $manual; then
    echo "個人記憶 DB がありません。memory-sqlite status で確認してください。" >&2
    exit 2
  fi
  exit 0
fi

lookup_script="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib/search-memory.py"
py_bin=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c '' >/dev/null 2>&1; then
    py_bin=$candidate
    break
  fi
done
if [ -z "$py_bin" ]; then
  echo "記憶の検索には Python が必要です。python3 か python を確認してください。" >&2
  exit 2
fi
export MSYS2_ENV_CONV_EXCL="${MSYS2_ENV_CONV_EXCL:+$MSYS2_ENV_CONV_EXCL;}AGENT_MEMORY_BASH_CWD"
if $manual; then
  export AGENT_MEMORY_BASH_CWD="$PWD"
  exec "$py_bin" -B "$lookup_script" --bash "$PWD" "$@"
fi

input=${input-$(cat 2>/dev/null || true)}
cwd=""
if command -v jq >/dev/null 2>&1; then
  cwd=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null | tr -d '\r')
fi
[ -n "$cwd" ] || cwd="$PWD"
if command -v cygpath >/dev/null 2>&1; then
  cwd=$(cygpath -u "$cwd" 2>/dev/null || printf '%s' "$cwd")
fi

history_db="${AGENT_HISTORY_DB:-$state/history.sqlite3}"
if [[ "$mode" == startup || "$mode" == core ]] && [ -f "$history_db" ]; then
  shared_bin="$(dirname "${BASH_SOURCE[0]}")/../bin"
  "$py_bin" -B "$shared_bin/memory-collector" --db "$history_db" workspace "$cwd" ||
    echo "既存資料の確認に失敗しました。作業履歴の収集状態を確認してください。" >&2
fi

[ -n "$input" ] || input='{}'
if ! printf '%s' "$input" | AGENT_MEMORY_BASH_CWD="$cwd" "$py_bin" -B "$lookup_script" --hook "$mode" "$cwd"; then
  case "$mode" in lookup|search|slug|history-projects) exit 2 ;; esac
  echo "<personal-memory-warning>個人記憶を取得できません。memory-sqlite status で保存先と文書の検査結果を確認してください。</personal-memory-warning>"
fi
