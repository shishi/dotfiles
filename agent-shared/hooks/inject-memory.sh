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

if $manual; then
  shift
  input=$(jq -n --arg prompt "$*" '{prompt:$prompt,memory_lookup_manual:true}') || exit 2
else
  input=${input-$(cat 2>/dev/null || true)}
fi
cwd=""
if command -v jq >/dev/null 2>&1; then
  cwd=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null | tr -d '\r')
fi
[ -n "$cwd" ] || cwd="$PWD"
if command -v cygpath >/dev/null 2>&1; then
  cwd=$(cygpath -u "$cwd" 2>/dev/null || printf '%s' "$cwd")
fi

slugify() { printf '%s' "$1" | tr ':/\\' '-'; }

normalize_remote() {
  # ssh/https/scp 形式を host/owner/repo へ正規化(.git / user@ / scheme を除去)
  local url="$1"
  url="${url%.git}"
  url="${url#ssh://}"
  url="${url#git+ssh://}"
  url="${url#git://}"
  url="${url#https://}"
  url="${url#http://}"
  url="${url#*@}"
  url="${url//:/\/}"
  printf '%s' "$url"
}

remote_identity() {
  local remote="$1" protocol host path authority
  case "$remote" in
    ssh://*|git+ssh://*|https://*|http://*|git://*)
      protocol=${remote%%://*}
      authority=${remote#*://}
      [[ "$authority" == */* ]] || return 1
      path=${authority#*/}
      host=${authority%%/*}
      host=${host##*@}
      case "$protocol:$host" in
        ssh:*:22|git+ssh:*:22|https:*:443|http:*:80|git:*:9418) host=${host%:*} ;;
      esac
      ;;
    *)
      [[ "$remote" == *://* || "$remote" =~ ^[A-Za-z]:[/\\] ]] && return 1
      [[ "$remote" =~ ^([^/:@]+@)?([^/:]+):([^\\].*)$ ]] || return 1
      host=${BASH_REMATCH[2]}
      path=${BASH_REMATCH[3]}
      ;;
  esac
  path=${path#/}
  path=${path%/}
  path=${path%.git}
  [ -n "$host" ] && [ -n "$path" ] || return 1
  printf '%s/%s' "$(printf '%s' "$host" | LC_ALL=C tr '[:upper:]' '[:lower:]')" "$path"
}

slug=""
project_identity=""
origin=$(git -C "$cwd" remote get-url origin 2>/dev/null | tr -d '\r' || true)
if [ -n "$origin" ]; then
  slug=$(slugify "$(normalize_remote "$origin")")
  project_identity=$(remote_identity "$origin" || true)
  [ -z "$project_identity" ] || slug=$(slugify "$project_identity")
fi
if [ -z "$project_identity" ]; then
  configured_id=$(git -C "$cwd" config --local --get agentMemory.projectId 2>/dev/null | tr -d '\r' || true)
  if [[ "$configured_id" =~ ^[a-zA-Z0-9._-]+$ ]]; then
    project_identity="local:$configured_id"
  elif [[ "$configured_id" =~ ^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+$ ]]; then
    configured_host=${configured_id%%/*}
    project_identity="$(printf '%s' "$configured_host" | LC_ALL=C tr '[:upper:]' '[:lower:]')/${configured_id#*/}"
    slug=$(slugify "$project_identity")
  else
    project_identity="directory:$cwd"
  fi
fi

if [ -z "$slug" ]; then
  ghq_root=$({ ghq root 2>/dev/null || git config --get ghq.root 2>/dev/null; } | head -1 | tr -d '\r')
  ghq_root="${ghq_root/#\~/$HOME}"
  [ -n "$ghq_root" ] || ghq_root="$HOME/ghq"
  if command -v cygpath >/dev/null 2>&1; then
    ghq_root=$(cygpath -u "$ghq_root" 2>/dev/null || printf '%s' "$ghq_root")
  fi
  case "$cwd" in
    "$ghq_root"/*) slug=$(slugify "${cwd#"$ghq_root"/}") ;;
  esac
fi

[ -n "$slug" ] || slug=$(slugify "$cwd")

project_path="projects/${slug}.md"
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

history_db="${AGENT_HISTORY_DB:-$state/history.sqlite3}"
if [[ "$mode" == startup || "$mode" == core ]] && [ -f "$history_db" ]; then
  shared_bin="$(dirname "${BASH_SOURCE[0]}")/../bin"
  "$py_bin" -B "$shared_bin/memory-collector" --db "$history_db" workspace "$cwd" ||
    echo "既存資料の確認に失敗しました。作業履歴の収集状態を確認してください。" >&2
fi

[ -n "$input" ] || input='{}'
if ! printf '%s' "$input" | "$py_bin" -B "$lookup_script" "$mode" "$project_path" "$project_identity"; then
  case "$mode" in lookup|search|slug|history-projects) exit 2 ;; esac
  echo "<personal-memory-warning>個人記憶を取得できません。memory-sqlite status で保存先と文書の検査結果を確認してください。</personal-memory-warning>"
fi
