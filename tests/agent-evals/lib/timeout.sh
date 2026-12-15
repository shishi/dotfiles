#!/usr/bin/env bash
set -eu
for tool in timeout gtimeout; do
  if command -v "$tool" >/dev/null; then exec "$tool" "$@"; fi
done

exec python3 -I -c '
import os, signal, subprocess, sys

def interrupted(signum, frame):
    sys.exit(128 + signum)

for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(sig, interrupted)

with subprocess.Popen(sys.argv[2:], start_new_session=True) as child:
    try:
        rc = child.wait(timeout=int(sys.argv[1]))
        sys.exit(rc if rc >= 0 else 128 - rc)
    except subprocess.TimeoutExpired:
        sys.exit(124)
    finally:
        if child.returncode is None:
            os.killpg(child.pid, signal.SIGKILL)
' "$@"
