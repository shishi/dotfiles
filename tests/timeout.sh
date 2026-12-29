#!/usr/bin/env bash
set -eu

helper=$(cd "$(dirname "$0")" && pwd -P)/agent-evals/lib/timeout.sh
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"
# Windows の実行ファイルは隣の DLL を読むので、symlink では起動できない
printf '#!%s\nexec "%s" "$@"\n' "$BASH" "$(command -v sleep)" >"$work/bin/sleep"
chmod +x "$work/bin/sleep"

run() { PATH="$work/bin" "$BASH" "$helper" "$@"; }

rc=0
out=$(run 5 "$BASH" -c 'read -r line; echo "$1:$line"; exit 7' _ 'a b' <<<input) || rc=$?
[ "$rc" = 7 ] && [ "$out" = 'a b:input' ] || { echo "unexpected command result: $rc $out" >&2; exit 1; }

for signal in timeout TERM; do
  rc=0
  run 1 "$BASH" -c '
    sleep 10 &
    echo $! > "$1"
    if [ "$2" = TERM ]; then kill -TERM "$PPID"; fi
    wait
  ' _ "$work/$signal" "$signal" || rc=$?
  expected=124
  if [ "$signal" = TERM ]; then expected=143; fi
  [ "$rc" = "$expected" ] || { echo "$signal: expected $expected, got $rc" >&2; exit 1; }
  pid=$(cat "$work/$signal")
  for _ in {1..20}; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.05
  done
  if kill -0 "$pid" 2>/dev/null; then
    echo "$signal: sleep is still running" >&2
    exit 1
  fi
done
echo "ok: timeout fallback"
