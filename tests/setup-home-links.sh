#!/usr/bin/env bash
# setup.sh が端末の状態を保持し、管理対象への link を張る契約を検証する。
set -u
# 実行したエージェントの印を消す。個人の git 設定の hook がエージェントの commit として検査しないようにする。
unset CLAUDECODE CODEX_THREAD_ID

case "$(uname -s)" in
  MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;;
esac

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
SETUP="$REPO/setup.sh"
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "ok: $1"; }
ng() { FAIL=$((FAIL + 1)); echo "NG: $1"; }
assert() { local description="$1"; shift; if "$@"; then ok "$description"; else ng "$description"; fi; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/setup-home-links.XXXXXX")" || exit 1
TMP="$(cd "$TMP" && pwd -P)" || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

DOTFILES="$TMP/dotfiles"
HOME_DIR="$TMP/home"
CONFIG_DIR="$TMP/config"
MEMORY_DIR="$TMP/agent-memory"
mkdir -p \
  "$DOTFILES/agent-shared/bin" "$DOTFILES/agent-shared/hooks" "$DOTFILES/agent-shared/git-hooks" \
  "$DOTFILES/claude" "$DOTFILES/codex/skills" \
  "$DOTFILES/fish" "$DOTFILES/nvim" "$DOTFILES/helix" \
  "$DOTFILES/nushell" "$DOTFILES/herdr-core" \
  "$DOTFILES/herdr-app" "$DOTFILES/hunk" \
  "$HOME_DIR/.claude" "$HOME_DIR/.codex" "$HOME_DIR/.agent-shared/skills" \
  "$CONFIG_DIR/hunk" "$TMP/appdata" "$TMP/herdr-app-home" "$MEMORY_DIR" "$TMP/bin"

cp "$SETUP" "$DOTFILES/setup.sh"
cp "$REPO/agent-shared/bin/resolve-memory-dir.sh" "$DOTFILES/agent-shared/bin/resolve-memory-dir.sh"
cp "$REPO/agent-shared/bin/managed-skills.sh" "$DOTFILES/agent-shared/bin/managed-skills.sh"
cp "$REPO/agent-shared/managed-skills.tsv" "$DOTFILES/agent-shared/managed-skills.tsv"
cp "$REPO/agent-shared/bin/install-dotfiles-hooks.sh" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/bin/check-dotfiles-portability.py" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/bin/skill-sources.py" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/git-hooks/"* "$DOTFILES/agent-shared/git-hooks/"
git -C "$DOTFILES" init -q
printf 'runtime\n' >"$HOME_DIR/.claude/history.jsonl"
printf 'runtime\n' >"$HOME_DIR/.codex/history.jsonl"
printf 'runtime\n' >"$HOME_DIR/.agent-shared/skills/local.txt"
# setup.sh が HOME の .gitconfig から張るリンク先。無いと Windows の git が設定を読めずに落ちる。
for gitconfig in .gitconfig.mac .gitconfig.linux .gitconfig.win .gitignore.global; do
  printf '' >"$DOTFILES/$gitconfig"
done
printf '' >"$DOTFILES/nushell/config.nu"
printf '' >"$DOTFILES/nushell/env.nu"
printf '' >"$DOTFILES/herdr-core/config.unix.toml"
printf '' >"$DOTFILES/herdr-core/config.windows.toml"
printf '{}\n' >"$DOTFILES/herdr-app/keys.windows.json"
printf '{}\n' >"$DOTFILES/herdr-app/keys.macos.json"
printf '{}\n' >"$DOTFILES/herdr-app/keys.linux.json"
mkdir -p "$DOTFILES/herdr-app/mods/"{launch-codex,launch-claude}
printf '// launcher\n' >"$DOTFILES/herdr-app/mods/launch-agent.js"
for mod in launch-codex launch-claude; do
  printf '{}\n' >"$DOTFILES/herdr-app/mods/$mod/mod.json"
done
app_home="$TMP/herdr-app-home"
persist_home=
printf 'theme = "github-dark-default"\n' >"$DOTFILES/hunk/config.toml"
printf 'theme = "old-theme"\n' >"$CONFIG_DIR/hunk/config.toml"
printf '{"local":true}\n' >"$CONFIG_DIR/hunk/state.json"
git -C "$MEMORY_DIR" init -q
git -C "$MEMORY_DIR" -c user.name=test -c user.email=test@example.invalid \
  -c commit.gpgSign=false commit --allow-empty -qm init

# 実マシンの任意 integration は fixture の対象外。
cat >"$TMP/hide-optional.sh" <<'EOF'
command() {
  if [ "${1:-}" = -v ]; then
    case "${2:-}" in claude | hunk) return 1 ;; esac
  fi
  builtin command "$@"
}
EOF

cat >"$TMP/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_GH_CALLS"
[ "$*" = "skill --help" ]
EOF
chmod +x "$TMP/bin/gh"
export FAKE_GH_CALLS="$TMP/gh-calls"

case "$(uname -s)" in
  MINGW* | MSYS*)
    HERDR_CORE_CONFIG="$TMP/appdata/herdr-core/config.toml"
    HERDR_CORE_SOURCE="$DOTFILES/herdr-core/config.windows.toml"
    app_home="$TMP/scoop/apps/herdr-app/current/data"
    persist_home="$TMP/scoop/persist/herdr-app/data"
    mkdir -p "$app_home" "$persist_home"
    printf '{"old": true}\n' >"$persist_home/keys.json"
    ;;
  *)
    HERDR_CORE_CONFIG="$CONFIG_DIR/herdr-core/config.toml"
    HERDR_CORE_SOURCE="$DOTFILES/herdr-core/config.unix.toml"
    ;;
esac
printf '{"old": true}\n' >"$app_home/keys.json"
case "$(uname -s)" in
  Darwin) HERDR_APP_KEYS_SOURCE="$DOTFILES/herdr-app/keys.macos.json" ;;
  Linux) HERDR_APP_KEYS_SOURCE="$DOTFILES/herdr-app/keys.linux.json" ;;
  *) HERDR_APP_KEYS_SOURCE="$DOTFILES/herdr-app/keys.windows.json" ;;
esac

run_setup() {
  HOME="$HOME_DIR" CODEX_HOME="$TMP/other-codex" PATH="$TMP/bin:$PATH" XDG_CONFIG_HOME="$CONFIG_DIR" XDG_STATE_HOME="$TMP/state" APPDATA="$TMP/appdata" \
    HERDR_APP_HOME="$app_home" \
    REMOTE_CONTAINERS=true AGENT_MEMORY_DIR="$MEMORY_DIR" \
    BASH_ENV="$TMP/hide-optional.sh" bash "$DOTFILES/setup.sh" \
    >"$TMP/setup.log" 2>&1
}

resolves_to() {
  local actual expected
  [ -L "$1" ] || return 1
  actual="$(realpath "$1")" || return 1
  expected="$(realpath "$2")" || return 1
  [ "$actual" = "$expected" ]
}

assert "setup succeeds" run_setup
assert "setup installs the commit guard" test -x "$DOTFILES/.git/hooks/pre-commit"
assert "setup builds the local skill sources table" test -s "$DOTFILES/.git/skill-sources.tsv"
assert "Hunk config is linked" resolves_to "$CONFIG_DIR/hunk/config.toml" "$DOTFILES/hunk/config.toml"
assert "Hunk runtime stays local" grep -qx '{"local":true}' "$CONFIG_DIR/hunk/state.json"
assert "herdr-core config is linked" resolves_to "$HERDR_CORE_CONFIG" "$HERDR_CORE_SOURCE"
assert "Herdr app replaces the existing keymap" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
if [ -n "${persist_home:-}" ]; then
  assert "Scoop persist has the new keymap for the next upgrade" resolves_to "$persist_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
  for mod in launch-codex launch-claude; do
    assert "Scoop persist has $mod main.js" resolves_to "$persist_home/mods/$mod/main.js" "$DOTFILES/herdr-app/mods/launch-agent.js"
    assert "Scoop persist has $mod manifest" resolves_to "$persist_home/mods/$mod/mod.json" "$DOTFILES/herdr-app/mods/$mod/mod.json"
  done
fi
assert "Claude home is linked" resolves_to "$HOME_DIR/.claude" "$DOTFILES/claude"
assert "Codex home is linked" resolves_to "$HOME_DIR/.codex" "$DOTFILES/codex"
assert "personal skills are linked" resolves_to "$HOME_DIR/.agent-shared/skills" "$DOTFILES/codex/skills"
assert "Claude runtime is preserved in backup" test -f "$HOME_DIR/.claude.back/history.jsonl"
assert "Codex runtime is preserved in backup" test -f "$HOME_DIR/.codex.back/history.jsonl"
assert "personal skill runtime is preserved in backup" test -f "$HOME_DIR/.agent-shared/skills.back/local.txt"
assert "Claude memory uses the canonical private repo" resolves_to "$DOTFILES/claude/memory" "$MEMORY_DIR"
assert "Codex memory uses the canonical private repo" resolves_to "$DOTFILES/codex/memory" "$MEMORY_DIR"
assert "setup synchronizes managed external skills" grep -q '^skill --help$' "$FAKE_GH_CALLS"

printf '{}\n' >"$DOTFILES/herdr-app/obsolete.json"
ln -sfn "$DOTFILES/herdr-app/obsolete.json" "$app_home/keys.json" || exit 1
rm "$DOTFILES/herdr-app/obsolete.json"
assert "setup can rerun over a dangling keymap link" run_setup
assert "rerun repairs a dangling keymap link" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
assert "rerun keeps Hunk config linked" resolves_to "$CONFIG_DIR/hunk/config.toml" "$DOTFILES/hunk/config.toml"
if [ ! -e "$HOME_DIR/.claude.back.1" ] && [ ! -e "$HOME_DIR/.codex.back.1" ]; then
  ok "rerun keeps correct links without extra backups"
else
  ng "rerun keeps correct links without extra backups"
fi

rm "$app_home/keys.json"
mkdir "$app_home/keys.json"
if run_setup; then ng "Herdr link failure stops setup"; else ok "Herdr link failure stops setup"; fi
assert "Herdr link failure identifies the destination" grep -Fq "$app_home/keys.json" "$TMP/setup.log"

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
