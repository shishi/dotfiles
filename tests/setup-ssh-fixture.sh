#!/bin/sh
export SETUP_TEST_BIN="$TMP/bin" SETUP_TEST_SSH="$REPO/agent-shared/bin/setup-ssh"
cat >"$DOTFILES/agent-shared/bin/setup-ssh" <<'EOF' || exit 1
#!/bin/sh
set -eu
bin=$(cd "$SETUP_TEST_BIN" && pwd -P)
export PATH="$bin:$PATH"
test "$(command -v ssh)" = "$bin/ssh"
exec "$SETUP_TEST_SSH" "$@"
EOF
chmod +x "$DOTFILES/agent-shared/bin/setup-ssh"
