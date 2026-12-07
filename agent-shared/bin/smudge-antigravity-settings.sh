#!/usr/bin/env bash
for py_bin in python3 python; do
  if command -v "$py_bin" >/dev/null 2>&1 && "$py_bin" -c '' >/dev/null 2>&1; then
    exec "$py_bin" "$(dirname "$0")/antigravity-settings-filter.py" smudge
  fi
done
echo "Antigravity requires a working Python 3 interpreter" >&2
exit 1
