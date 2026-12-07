#!/usr/bin/env bash
set -eu

hooks_dir="$(cd "$(dirname "$0")" && pwd)"
action=$1
if [[ $action == memory-* ]]; then
  memory="$HOME/.agent-shared/memory"
  if [ ! -e "$memory/.git" ]; then
    memory=$(bash "$hooks_dir/../bin/resolve-memory-dir.sh")
  fi
fi
case "$action" in
  memory-startup) set -- "$hooks_dir/inject-memory.sh" "$memory" ;;
  memory-lookup)  set -- "$hooks_dir/inject-memory.sh" "$memory" lookup ;;
  herdr-nudge)    set -- "$hooks_dir/herdr-skill-nudge.sh" ;;
  outward-readback-capture) set -- "$hooks_dir/outward-write-readback.sh" ;;
  outward-readback-emit) set -- ;;
  *) echo "Unknown hook: $1" >&2; exit 1 ;;
esac
for py_bin in python3 python; do
  if command -v "$py_bin" >/dev/null 2>&1 && "$py_bin" -c '' >/dev/null 2>&1; then
    exec "$py_bin" "$hooks_dir/lib/antigravity-hook.py" "$action" "$BASH" "$@"
  fi
done
echo "Antigravity requires a working Python 3 interpreter" >&2
exit 1
