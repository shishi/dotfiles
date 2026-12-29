#!/usr/bin/env bash
tm_progress_criteria() {
  sed -n '/^<!-- shared-progress -->$/,/^<!-- end-shared-progress -->$/ { /^<!-- /d; p; }' \
    "$HOOK_DIR/task-monitor-judge-prompt.md"
}

# 確認の間隔 (分)。n 回目 (0 始まり) の確認までの待ち時間で、10・20・40 分の後は 40 分ごと。
# 60 分以下に保つのは、Codex で待機から戻ったエージェントが 1 時間のプロンプトキャッシュを使えるようにするため。
tm_interval() {
  case $1 in
    0) echo 10 ;;
    1) echo 20 ;;
    *) echo 40 ;;
  esac
}

# 1 分の秒数。テストで待ち時間を縮めるために上書きする。
TASK_MONITOR_MINUTE=${TASK_MONITOR_MINUTE:-60}

tm_reset() {
  rm -f "$1/round" "$1/idle" "$1/mark" "$1/seen" "$1/waited"
}

tm_state_dir() {
  [[ $2 =~ ^[a-zA-Z0-9._-]+$ && $2 != . && $2 != .. ]] || return 1
  local d="${TASK_MONITOR_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/task-monitor}/$1/$2"
  mkdir -p "$d" && printf '%s\n' "$d"
}

# 子エージェントの会話記録 (Claude の会話記録・Codex の rollout の JSONL) の末尾を、
# 操作・結果・本文を 1 行ずつにして返す: tm_excerpt <file> [bytes] [result]
# 操作は 200 文字、本文は 300 文字、結果は先頭 200 文字に縮める。result を指定すると、それより長い結果は
# 先頭と末尾を半分ずつ残して間を「 … 」にする (検証の結果は出力の後半にあることが多いため)。
# シェルの出力は形式を問わずそのまま末尾を読む。出力の中身から会話記録かどうかを推測しない。
tm_excerpt() {
  local file=$1 bytes=${2:-3000} result=${3:-0}
  jq -R -r --argjson r "$result" '
    def clip($n): tostring | gsub("\\s+"; " ") | .[0:$n];
    def result_clip: tostring | gsub("\\s+"; " ") |
      if $r == 0 then .[0:200]
      elif length > $r then .[0:($r / 2 | floor)] + " … " + .[length - ($r / 2 | floor):]
      else . end;
    def text_of: if type == "array" then map(.text? // empty) | join(" ") else . end;
    fromjson? |
    if .type == "assistant" or .type == "user" then
      .message.content | if type == "array" then .[] else {type: "text", text: .} end |
      if .type == "tool_use" then "[tool] \(.name) \(.input | clip(200))"
      elif .type == "tool_result" then "[result] \(.content | text_of | result_clip)"
      elif .type == "text" and (.text | length) > 0 then "[text] \(.text | clip(300))"
      else empty end
    elif .type == "response_item" then
      .payload |
      if .type == "function_call" or .type == "custom_tool_call" or .type == "local_shell_call" then
        "[tool] \(.name // .type) \((.arguments // .input // .action // "") | clip(200))"
      elif .type == "function_call_output" or .type == "custom_tool_call_output" then
        "[result] \(.output | text_of | result_clip)"
      elif .type == "message" and .role == "assistant" then
        "[text] \(.content | text_of | clip(300))"
      else empty end
    else empty end
  ' "$file" | tail -c "$bytes"
}

# シェルのタスクが動いているかを、出力の中身とは別に示す: tm_activity <output-file>
# 出力ファイルの大きさと最後に書かれてからの秒数に加え、その出力ファイルを標準出力か標準エラーにしている
# プロセスと子孫の数・名前・CPU 秒の合計を返す。出力を最後にまとめて書くコマンドでも、生きているかを判断できる。
# プロセスは /proc の fd で出力ファイルから特定する (Linux と Git Bash の MSYS)。/proc の無い OS では見られないと返す。
tm_activity() {
  local helper_dir=${2:-}
  local out=$1 size mtime now p fd pid name tick line
  now=$(date +%s)
  if read -r size mtime < <(stat -c '%s %Y' "$out" 2>/dev/null || stat -f '%z %m' "$out" 2>/dev/null); then
    printf 'output: %s bytes, last written %ss ago\n' "$size" $((now - mtime))
  fi
  if [ ! -d /proc/self/fd ]; then
    echo "processes: not observable on this OS"
    return 0
  fi
  tick=$(getconf CLK_TCK 2>/dev/null || echo 100)
  local -a parent=() comm=() ticks=() roots=()
  for p in /proc/[0-9]*; do
    pid=${p#/proc/}
    # comm は括弧内に空白を含みうるため、最後の ") " より後を欄として読む
    read -r line 2>/dev/null < "$p/stat" || continue
    name=${line#*(}; name=${name%)*}
    set -- ${line##*) }
    parent[$pid]=$2 comm[$pid]=$name ticks[$pid]=$(( ${12:-0} + ${13:-0} ))
    for fd in 1 2; do
      # -ef は同じファイルかを外部コマンドなしで比べる (プロセスごとに readlink を起動すると数秒かかる)
      [ "$p/fd/$fd" -ef "$out" ] && { roots[$pid]=1; break; }
    done
  done
  # Git Bash の /proc には Windows のプログラムが起動したプロセスが現れないため、Windows のプロセスの親子関係で数える
  local first=${!roots[*]} wins=() w wn wnames wcpu wintree="$helper_dir/task-monitor-wintree.ps1"
  first=${first%% *}
  if [ -n "$first" ] && [ -r "$wintree" ] && [ -r "/proc/$first/winpid" ] && command -v powershell.exe >/dev/null; then
    for pid in "${!roots[@]}"; do read -r w 2>/dev/null < "/proc/$pid/winpid" && wins+=("$w"); done
    if [ "${#wins[@]}" -gt 0 ] && IFS="|" read -r wn wnames wcpu < <(powershell.exe -NoProfile -ExecutionPolicy Bypass \
         -File "$(cygpath -w "$wintree")" "${wins[@]}" 2>/dev/null | tr -d '\r') &&
       [[ $wn =~ ^[1-9][0-9]*$ ]]; then
      printf 'processes: %s alive (%s), cpu %ss total\n' "$wn" "$wnames" "$wcpu"
      return 0
    fi
  fi
  local -a seen=()
  local queue=("${!roots[@]}") names=() total=0
  while [ ${#queue[@]} -gt 0 ]; do
    pid=${queue[0]}; queue=("${queue[@]:1}")
    [ -n "${seen[$pid]:-}" ] && continue
    seen[$pid]=1 names+=("${comm[$pid]}") total=$((total + ${ticks[$pid]:-0}))
    for p in "${!parent[@]}"; do [ "${parent[$p]}" = "$pid" ] && queue+=("$p"); done
  done
  if [ ${#seen[@]} -eq 0 ]; then
    echo "processes: none (the task's processes have exited)"
  else
    printf 'processes: %s alive (%s), cpu %s.%02ds total\n' "${#seen[@]}" "$(printf '%s\n' "${names[@]}" | sort -u | paste -sd, -)" \
      $((total / tick)) $(( (total % tick) * 100 / tick ))
  fi
}

tm_link_session() {
  local parent session
  [[ ${AGENT_RECOVERY_FILE:-} =~ ^/.*/agent-recover-[a-zA-Z0-9_-]+/session$ ]] || return 0
  [ "${AGENT_DELEGATED_SESSION:-}" != 1 ] || return 0
  [[ ${AGENT_RECOVERY_HOME:-} == "$HOME" ]] || return 0
  parent=${AGENT_RECOVERY_FILE%/*}
  session=$(jq -r 'select(.agent_id == null and .parent_session_id == null) | .session_id // empty' <<<"$1")
  if [[ $session =~ ^[a-zA-Z0-9_-]+$ && -O $parent && ! -L $parent && ! -L $AGENT_RECOVERY_FILE ]]; then
    (umask 077; printf '%s\n' "$session" > "$AGENT_RECOVERY_FILE")
  fi
}
