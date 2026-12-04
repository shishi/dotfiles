#!/usr/bin/env bash
# SessionStart hook: herdr-core の端末 (HC_TERMINAL_ID) の中の各 agent に、対応する skill の使用を促す。
# fail-open: herdr-core の外では何も出力せず正常終了する。
set -u

if [ -n "${HC_TERMINAL_ID:-}" ]; then
  cat <<'EOF'
<herdr-context>
このセッションは herdr-core の端末の中で動いています (HC_TERMINAL_ID が設定されています)。
端末の操作・実行・観測は herdr-core、利用者に見せる画面の操作は herdr-app の手順を使ってください。
この端末では HERDR_ENV=1 でも旧 Herdr の中ではないため、herdr skill と herdr コマンドは使わないでください。
</herdr-context>
EOF
fi
exit 0
