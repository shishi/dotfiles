#!/usr/bin/env bash
# 記憶の保存を job に積んで直ちに返し、通信を伴う同期・commit・push は端末から切り離した
# 1 つの worker が積まれた順に行う。利用者を保存の完了まで待たせないための仕組み。
#
# usage:
#   memory-write-queue.sh pending <要旨>          保存予定の印を残し、そのパスを出力する
#   memory-write-queue.sh patch [--pending <印>] <memory-link> <base-commit> <patch-file> <message> <path>...
#   memory-write-queue.sh decision <memory-decision の引数>...   値は標準入力
#   memory-write-queue.sh resume                  止まった worker の代わりを切り離して起動する
#   memory-write-queue.sh drain                   積まれた job を処理する (worker が使う)
#   memory-write-queue.sh wait-idle               前面の保存の前に、job と lock が無くなるまで待つ
#
# 状態は記憶 repo の .git に置く。
#   memory-write-jobs/<順番>/        未処理の job (kind・args・patch・stdin)。.pending-* は保存予定の印
#   memory-write-jobs.lock/pid       worker の lock
#   memory-write-failed/<順番>/      失敗した job と log。毎入力の inject-memory.sh lookup が警告する
set -u
umask 077

BIN_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
warn() { echo "memory-write-queue: $1" >&2; }

state="$HOME/.local/state/agent-memory"
if [[ -e "$state/personal.active" || -L "$state/personal.active" || -e "$state/personal.sqlite3" || -L "$state/personal.sqlite3" ]]; then
  case "${1:-}" in
    wait-idle) exit 0 ;;
    decision) shift; exec python3 -B "$BIN_DIR/memory-decision" "$@" ;;
    patch)
      shift
      if [ "${1:-}" = --pending ]; then
        warn "移行前の保存予定が残っています。内容を確認し、SQLite の現在の版に対して保存してください。"
        exit 2
      fi
      exec bash "$BIN_DIR/memory-write-finish.sh" --patch "$@" ;;
    *) warn "個人記憶は SQLite に直接保存します。memory-sqlite status で確認してください。"; exit 2 ;;
  esac
fi

resolve_gitdir() {
  local repo
  repo="$(bash "$BIN_DIR/resolve-memory-dir.sh")" || return 1
  repo="$(cd "$repo" 2>/dev/null && pwd -P)" || return 1
  printf '%s\n' "$repo"
  git -C "$repo" rev-parse --absolute-git-dir
}

order_key() { python3 -c 'import time; print(time.time_ns())'; }

# 書き終えた job だけを worker に見せるため、隠し名で作ってから改名する。
new_job() {
  local key tmp
  key="$(order_key)" || return 1
  tmp="$jobs/.new-$key-$$"
  mkdir "$tmp" || return 1
  printf '%s\n' "$tmp"
}

publish_job() { # $1=作成中の job
  local final="$jobs/$(basename "$1" | sed 's/^\.new-//')"
  mv "$1" "$final" || return 1
  printf 'QUEUED %s\n' "$final"
}

start_worker() {
  if python3 -c 'import os; os.fork; os.setsid' 2>/dev/null; then
    # setsid で端末とセッションから切り離す。呼び出したエージェントや端末が終わっても保存は続く。
    python3 -c 'import os, sys
if os.fork():
    sys.exit(0)
os.setsid()
os.chdir("/")
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
os.dup2(fd, 1)
os.dup2(fd, 2)
os.execvp("bash", ["bash", sys.argv[1], "drain"])' "$BIN_DIR/memory-write-queue.sh" "$gitdir/memory-write-worker.log"
  else
    # fork・setsid の無い Windows の Python では nohup で切り離す。
    # nohup を待つ subshell も呼出元の pipe を開いたままにしないよう、起動前に出力を切り替える。
    (exec </dev/null >>"$gitdir/memory-write-worker.log" 2>&1; cd / && nohup bash "$BIN_DIR/memory-write-queue.sh" drain &)
  fi
}

lock_is_stale() {
  local holder
  holder="$(cat "$queue_lock/pid" 2>/dev/null)"
  if [ -n "$holder" ]; then
    ! kill -0 "$holder" 2>/dev/null
  else
    # mkdir と pid の書込の間に落ちた lock。書込中の worker と区別するため 1 分待つ。
    [ -n "$(find "$queue_lock" -maxdepth 0 -mmin +1 2>/dev/null)" ]
  fi
}

next_job() {
  find "$jobs" -mindepth 1 -maxdepth 1 -type d ! -name '.*' 2>/dev/null | sort | head -n 1
}

# 前面の保存 (別セッションや --wait) の lock が外れるまで待つ。上限は通信の詰まりも待てる 10 分。
wait_writer_idle() {
  local deadline=$(( $(date +%s) + 600 ))
  until bash "$BIN_DIR/memory-write-lock.sh" idle "$repo" 2>/dev/null; do
    [ "$(date +%s)" -lt "$deadline" ] || return 1
    sleep 1
  done
}

# 1 件の上限。通信が止まった push で後続の job まで止めないよう、通常の数秒に十分な余裕を取って 15 分。
JOB_LIMIT=${MEMORY_WRITE_JOB_LIMIT:-900}

# Windows の Python を挟むとプロセスグループが切れるため、子孫を調べて止める。
# Git Bash の子孫は TERM の trap で lock を外すので、終わるまで待つ。
stop_windows_tree() { # $1=PID
  local listed shell_pids=$1 windows_pids="" pid waited=0
  if listed="$(ps -el | python3 "$BIN_DIR/../hooks/lib/process_tree.py" "$1" | tr -d '\r')" && [ -n "$listed" ]; then
    { read -r shell_pids; read -r windows_pids; } <<<"$listed"
  fi
  for pid in $shell_pids; do kill -TERM "$pid" 2>/dev/null; done
  for pid in $windows_pids; do MSYS2_ARG_CONV_EXCL='*' taskkill /F /PID "$pid" >/dev/null 2>&1; done
  for pid in $shell_pids; do
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt 30 ]; do
      sleep 1
      waited=$((waited + 1))
    done
    # 残ると、呼出元の wait が終わらず後続の job も止まる。
    kill -KILL "$pid" 2>/dev/null
  done
}

run_with_limit() { # $1=job $2...=コマンド。上限を過ぎたら、通信中の git を含むプロセスグループごと TERM で止める
  local job=$1 grouped=false watcher status
  shift
  if python3 -c 'import os; os.setpgrp' 2>/dev/null; then
    python3 -c 'import os, sys; os.setpgrp(); os.execvp(sys.argv[1], sys.argv[1:])' "$@" &
    grouped=true
  else
    "$@" &
  fi
  local pid=$!
  # 見張りは job の log・result を開いたままにしないよう出力を閉じ、job が終われば 1 秒以内に終わる。
  (
    exec </dev/null >/dev/null 2>&1
    waited=0
    while kill -0 "$pid" 2>/dev/null; do
      if [ "$waited" -ge "$JOB_LIMIT" ]; then
        : >"$job/stopped"
        if [ "$grouped" = true ]; then
          kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid"
        else
          stop_windows_tree "$pid"
        fi
        exit 0
      fi
      sleep 1
      waited=$((waited + 1))
    done
  ) &
  watcher=$!
  wait "$pid"
  status=$?
  # 止めた job の後始末が終わるまで、次の job に進まない。
  [ ! -e "$job/stopped" ] || wait "$watcher"
  return "$status"
}

attempt_job() { # $1=job。成功したら job が作った commit (無ければ空) を $job/result に書く
  local job=$1 kind args=()
  kind="$(cat "$job/kind")" || return 1
  while IFS= read -r -d '' arg; do args+=("$arg"); done <"$job/args"
  if ! wait_writer_idle; then
    echo "memory-write-queue: another writer kept the memory lock for 10 minutes" >>"$job/log"
    : >"$job/stopped"
    return 1
  fi
  case "$kind" in
    patch)
      MEMORY_WRITE_WORKER=1 run_with_limit "$job" bash "$BIN_DIR/memory-write-finish.sh" --patch \
        "${args[0]}" "${args[1]}" "$job/patch" "${args[@]:2}" >"$job/result" 2>>"$job/log"
      ;;
    decision)
      MEMORY_WRITE_WORKER=1 run_with_limit "$job" python3 "$BIN_DIR/memory-decision" "${args[@]}" --wait \
        <"$job/stdin" >"$job/result" 2>>"$job/log"
      ;;
    *) echo "memory-write-queue: unknown job kind" >>"$job/log"; return 1 ;;
  esac
}

run_job() { # $1=job。stderr は job の log へ、試行ごとに開いて閉じる
  local job=$1 tries=0 before
  while :; do
    before="$(git -C "$repo" rev-parse HEAD 2>/dev/null)"
    attempt_job "$job" && return 0
    # 上限で止めた job と、前面の lock を待ちきれなかった job はやり直さない。
    if [ -e "$job/stopped" ]; then
      echo "memory-write-queue: stopped after the time limit" >>"$job/log"
      return 1
    fi
    tries=$((tries + 1))
    [ "$tries" -lt 3 ] || return 1
    # decision の job は最新版で読み直すので、同期から lock までの間に別の端末が push しても
    # やり直せる。patch の job は、idle を確かめてから lock を取るまでの間に別の writer が lock を
    # 取った場合 (何も commit されず、いま別の writer が lock を持つ) だけやり直す。
    [ "$(cat "$job/kind")" = decision ] && continue
    [ "$(git -C "$repo" rev-parse HEAD 2>/dev/null)" = "$before" ] \
      && ! bash "$BIN_DIR/memory-write-lock.sh" idle "$repo" 2>/dev/null || return 1
  done
}

drain() {
  local job head
  while :; do
    if ! mkdir "$queue_lock" 2>/dev/null; then
      lock_is_stale || exit 0
      # 同時に stale と判定した別の worker が、取り直された lock を消さないよう改名してから消す。
      stale="$queue_lock.stale-$$"
      mv "$queue_lock" "$stale" 2>/dev/null && rm -rf "$stale"
      continue
    fi
    echo $$ >"$queue_lock/pid"
    trap 'rm -rf "$queue_lock"' EXIT
    while job="$(next_job)" && [ -n "$job" ]; do
      if run_job "$job"; then
        rm -rf "$job"
      elif ! { mkdir -p "$failed" && mv "$job" "$failed/"; }; then
        # 移せない job を処理し直し続けないよう、ここで止める。job は残り、10 分後に警告される。
        warn "failed job could not be moved: $job"
        rm -rf "$queue_lock"
        exit 1
      fi
    done
    rm -rf "$queue_lock"
    trap - EXIT
    # lock を外す直前に積まれた job は、その呼出しの worker が lock を取れずに終わっている。
    [ -n "$(next_job)" ] || exit 0
  done
}

{ read -r repo && read -r gitdir; } < <(resolve_gitdir) && [ -n "${gitdir:-}" ] \
  || { warn "memory repo could not be resolved"; exit 1; }
jobs="$gitdir/memory-write-jobs"
failed="$gitdir/memory-write-failed"
queue_lock="$gitdir/memory-write-jobs.lock"
mkdir -p "$jobs" || { warn "job directory could not be created"; exit 1; }

command=${1:-}
[ "$#" -gt 0 ] && shift
case "$command" in
  pending)
    [ -n "${1:-}" ] || { warn "usage: pending <summary>"; exit 2; }
    mark="$jobs/.pending-$(order_key)-$$"
    printf '%s\n' "$1" >"$mark" || exit 1
    printf '%s\n' "$mark"
    ;;
  patch)
    mark=""
    if [ "${1:-}" = --pending ]; then mark=$2; shift 2; fi
    if [ "$#" -lt 5 ]; then
      warn "usage: patch [--pending <mark>] <memory-link> <base-commit> <patch-file> <message> <path>..."
      exit 2
    fi
    case "$mark" in
      ''|"$jobs"/.pending-*) ;;
      *) warn "pending mark is not one made by this command"; exit 2 ;;
    esac
    [ -f "$3" ] && [ -r "$3" ] || { warn "patch file is unavailable"; exit 1; }
    # worker は / から動くので、link は絶対パスにして記憶 repo と一致するか確かめておく。
    link="$(cd "$1" 2>/dev/null && pwd -P)" && [ "$link" = "$repo" ] \
      || { warn "memory link does not resolve to the canonical repo"; exit 1; }
    job="$(new_job)" || { warn "job could not be created"; exit 1; }
    echo patch >"$job/kind" && cp -- "$3" "$job/patch" \
      && printf '%s\0' "$link" "$2" "$4" "${@:5}" >"$job/args" \
      || { rm -rf "$job"; warn "job could not be written"; exit 1; }
    # 通信なしで分かる誤りは、積む前にここで返す。
    fail_enqueue() { rm -rf "$job"; warn "$1"; exit 1; }
    git -C "$repo" cat-file -e "$2^{commit}" 2>/dev/null || fail_enqueue "base commit is unknown"
    numstat="$(git -C "$repo" apply --numstat -- "$job/patch")" || fail_enqueue "memory patch could not be read"
    while IFS=$'\t' read -r _ _ path; do
      found=false
      for allowed in "${@:5}"; do [ "$path" = "$allowed" ] && found=true; done
      [ "$found" = true ] || fail_enqueue "unexpected patch path: $path"
    done <<<"$numstat"
    publish_job "$job" || { rm -rf "$job"; exit 1; }
    [ -z "$mark" ] || rm -f -- "$mark"
    # 起動に失敗しても job は積まれている。次に積むときか resume で処理される。
    start_worker || warn "worker could not be started; run resume"
    ;;
  decision)
    job="$(new_job)" || { warn "job could not be created"; exit 1; }
    echo decision >"$job/kind" && cat >"$job/stdin" && printf '%s\0' "$@" >"$job/args" \
      || { rm -rf "$job"; warn "job could not be written"; exit 1; }
    publish_job "$job" || { rm -rf "$job"; exit 1; }
    start_worker || warn "worker could not be started; run resume"
    ;;
  resume)
    start_worker
    ;;
  drain)
    drain
    ;;
  wait-idle)
    [ -n "${MEMORY_WRITE_WORKER:-}" ] && exit 0
    # job が残るのに worker がいなければ (再起動の後など)、起こしてから待つ。
    if [ -n "$(next_job)" ] && { [ ! -d "$queue_lock" ] || lock_is_stale; }; then
      start_worker
    fi
    deadline=$(( $(date +%s) + 600 ))
    while [ -n "$(next_job)" ] || { [ -d "$queue_lock" ] && ! lock_is_stale; }; do
      [ "$(date +%s)" -lt "$deadline" ] || { warn "queued memory saves did not finish within 10 minutes"; exit 1; }
      sleep 1
    done
    ;;
  *)
    warn "usage: pending | patch | decision | resume | drain | wait-idle"
    exit 2
    ;;
esac
