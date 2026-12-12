#!/usr/bin/env bash
# 旧 Codex 登録からもバックグラウンド処理の監視へ到達できるようにします。
if [ "${1:-}" = codex ] && [ "${2:-}" = stop ]; then
  exec bash "$(dirname "${BASH_SOURCE[0]}")/task-monitor.sh" codex stop
fi
exit 0
