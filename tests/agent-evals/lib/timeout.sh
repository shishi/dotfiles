#!/usr/bin/env bash
set -eu
for tool in timeout gtimeout; do
  if command -v "$tool" >/dev/null; then exec "$tool" "$@"; fi
done

limit=$1
shift
# コマンドとタイマーを別々のプロセスグループにし、終了時に子孫もまとめて止める。
set -m
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 124' ALRM
trap 'exit 125' USR1
cleanup() {
  trap '' ALRM USR1 HUP INT TERM
  for pid in $(jobs -p); do
    kill -KILL -- "-$pid" 2>/dev/null || :
  done
  wait 2>/dev/null
}
trap cleanup EXIT

"$@" <&0 &
job=$!
(
  if sleep "$limit"; then kill -ALRM "$$"; else kill -USR1 "$$"; fi
) &
wait "$job" 2>/dev/null
