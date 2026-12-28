#!/usr/bin/env bash
# A failed clone must not replace an existing ~/.emacs.d.
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/setup-emacs.XXXXXX")" || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

DOTFILES="$TMP/dotfiles"
HOME_DIR="$TMP/home"
CONFIG_DIR="$TMP/config"
mkdir -p \
  "$DOTFILES/fish" "$DOTFILES/nvim" "$DOTFILES/helix" "$DOTFILES/nushell" \
  "$DOTFILES/opencode/skills" "$DOTFILES/opencode/agent" "$DOTFILES/agent-shared/kata/dist/opencode" \
  "$DOTFILES/opencode/plugin" "$DOTFILES/agent-shared/bin" \
  "$HOME_DIR/.emacs.d" "$CONFIG_DIR" "$TMP/bin" || exit 1
cp "$REPO/setup.sh" "$DOTFILES/setup.sh" || exit 1
touch "$DOTFILES/opencode/opencode.json" "$DOTFILES/agent-shared/AGENTS.md" \
  "$DOTFILES/nushell/config.nu" "$DOTFILES/nushell/env.nu" \
  "$DOTFILES/.vimrc" "$DOTFILES/.gvimrc" "$TMP/gitconfig" || exit 1
printf 'user config\n' >"$TMP/init.el" || exit 1
cp "$TMP/init.el" "$HOME_DIR/.emacs.d/init.el" || exit 1

cat >"$TMP/bin/fail-ssh" <<'EOF'
#!/usr/bin/env bash
printf 'SSH argument: %s\n' "$@" >&2
exit 1
EOF
chmod +x "$TMP/bin/fail-ssh" || exit 1
cp "$TMP/bin/fail-ssh" "$TMP/bin/ssh" || exit 1
. "$REPO/tests/setup-ssh-fixture.sh" || exit 1

# The missing WezTerm directory stops setup after the Emacs step.
run_setup() {
  HOME="$HOME_DIR" XDG_CONFIG_HOME="$CONFIG_DIR" REMOTE_CONTAINERS=false PATH="$TMP/bin:$PATH" \
    APPDATA="$TMP/appdata" LOCALAPPDATA="$TMP/localappdata" HERDR_APP_HOME="$TMP/herdr-app-home" \
    GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$TMP/gitconfig" GIT_CONFIG_COUNT=0 GIT_CONFIG_PARAMETERS= \
    GIT_ALLOW_PROTOCOL=ssh GIT_SSH_VARIANT=ssh \
    bash "$DOTFILES/setup.sh" >"$TMP/setup.log" 2>&1
}

unset GIT_SSH_COMMAND GIT_SSH
run_setup
grep -Fxq 'SSH argument: StrictHostKeyChecking=accept-new' "$TMP/setup.log" || { cat "$TMP/setup.log" >&2; exit 1; }
GIT_SSH_COMMAND=fail-ssh run_setup
if grep -Fq StrictHostKeyChecking "$TMP/setup.log"; then exit 1; fi

if grep -Fxq "SSH argument: git-upload-pack 'shishi/emacs.git'" "$TMP/setup.log" &&
   [ ! -L "$HOME_DIR/.emacs.d" ] &&
   [ ! -L "$HOME_DIR/.emacs.d/init.el" ] &&
   cmp -s "$TMP/init.el" "$HOME_DIR/.emacs.d/init.el"; then
  echo "PASS=1 FAIL=0"
else
  cat "$TMP/setup.log" >&2
  echo "PASS=0 FAIL=1"
  exit 1
fi
