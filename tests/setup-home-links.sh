#!/usr/bin/env bash
# setup.sh が端末の状態を保持し、管理対象への link を張る契約を検証する。
set -u
# 実行したエージェントの印を消す。個人の git 設定の hook がエージェントの commit として検査しないようにする。
unset CLAUDECODE CODEX_THREAD_ID ANTIGRAVITY_AGENT ANTIGRAVITY_CONVERSATION_ID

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
  "$DOTFILES/claude/agents" "$DOTFILES/claude/hooks" "$DOTFILES/claude/rules" "$DOTFILES/claude/skills" "$DOTFILES/claude/commands" "$DOTFILES/claude/output-styles" "$DOTFILES/opencode/plugin" "$DOTFILES/opencode/themes" "$DOTFILES/codex/agents" "$DOTFILES/codex/skills" \
  "$DOTFILES/fish" "$DOTFILES/nvim" "$DOTFILES/helix" "$DOTFILES/opencode/skills" "$DOTFILES/opencode/agent" "$DOTFILES/opencode/kata" "$DOTFILES/opencode/commands" \
  "$DOTFILES/nushell" "$DOTFILES/herdr-core" \
  "$DOTFILES/herdr-app" "$DOTFILES/hunk" \
  "$HOME_DIR/.claude" "$HOME_DIR/.codex" "$HOME_DIR/.agent-shared/skills" \
  "$CONFIG_DIR/hunk" "$TMP/appdata" "$TMP/localappdata" "$TMP/herdr-app-home" "$MEMORY_DIR" "$TMP/bin"

printf '{}\n' >"$DOTFILES/opencode/opencode.json"
printf '{}\n' >"$DOTFILES/opencode/opencode.json"
printf 'agents\n' >"$DOTFILES/opencode/AGENTS.md"
printf 'claude\n' >"$DOTFILES/claude/CLAUDE.md"
printf '{}\n' >"$DOTFILES/claude/settings.json"
printf '{}' >"$DOTFILES/claude/keybindings.json"
printf '#!/bin/sh\n' >"$DOTFILES/claude/statusline.sh"
cp "$SETUP" "$DOTFILES/setup.sh"
cp "$REPO/.gitattributes" "$DOTFILES/"
agy_config="$HOME_DIR/.gemini/config"
mkdir -p "$agy_config/projects" "$agy_config/plugins/kata" "$agy_config/plugins/local"
echo previous >"$agy_config/plugins/kata/state"
echo previous-backup >"$agy_config/kata.back"
echo local >"$agy_config/plugins/local/state"
cp -R "$REPO/antigravity" "$DOTFILES/"
(cd "$TMP" && HOME="$HOME_DIR" bash "$REPO/agent-shared/bin/clean-antigravity-settings.sh" <"$DOTFILES/antigravity/settings.json") >"$TMP/public-settings.json" || exit 1
cp "$TMP/public-settings.json" "$DOTFILES/antigravity/settings.json"
mkdir -p "$DOTFILES/agent-shared/kata/dist"
cp -R "$REPO/agent-shared/kata/dist/antigravity" "$DOTFILES/agent-shared/kata/dist/"
cp "$REPO/codex/AGENTS.md" "$DOTFILES/codex/"
for file in config.toml hooks.json teachme-biz.config.toml g-dev.config.toml g-dev-design.config.toml g-dev-gokigen-super-express.config.toml g-dev-qa.config.toml; do
  printf '' >"$DOTFILES/codex/$file"
done
for file in AGENTS.md GEMINI.md skills.json hooks.json; do
  echo original >"$agy_config/$file"
done
echo previous >"$agy_config/hooks.json.back"
agy_cli="$HOME_DIR/.gemini/antigravity-cli"
mkdir -p "$agy_cli/brain"
echo history >"$agy_cli/brain/state"
printf '{"agentMode":null,"toolPermission":"future-mode","trustedWorkspaces":["local"],"model":"example","permissions":{"deny":["command(local)"],"allow":["command(inspect)"]}}\n' >"$TMP/previous-settings"
cp "$TMP/previous-settings" "$agy_cli/settings.json"
git -C "$DOTFILES" init -q || exit 1
for skill in agent-delegation review-gate; do
  mkdir -p "$DOTFILES/claude/skills/$skill"
  cp "$REPO/claude/skills/$skill/SKILL.md" "$DOTFILES/claude/skills/$skill/" || exit 1
  path="codex/skills/$skill"
  target="../../claude/skills/$skill"
  case "$(uname -s)" in
    MINGW* | MSYS*)
      printf %s "$target" >"$DOTFILES/$path"
      oid=$(git -C "$DOTFILES" hash-object -w -- "$path") || exit 1
      git -C "$DOTFILES" update-index --add --cacheinfo "120000,$oid,$path" || exit 1
      ;;
    *) ln -s "$target" "$DOTFILES/$path" || exit 1 ;;
  esac
done
printf '{"mcpServers":{"local":{"command":"example"}}}\n' >"$TMP/mcp-original"
cp "$TMP/mcp-original" "$agy_config/mcp_config.json"
echo runtime >"$agy_config/config.json"
echo state >"$agy_config/projects/state"
cp "$REPO/agent-shared/bin/resolve-memory-dir.sh" "$DOTFILES/agent-shared/bin/resolve-memory-dir.sh"
cp "$REPO/agent-shared/bin/managed-skills.sh" "$DOTFILES/agent-shared/bin/managed-skills.sh"
cp "$REPO/agent-shared/managed-skills.tsv" "$DOTFILES/agent-shared/managed-skills.tsv"
cp "$REPO/agent-shared/bin/"{antigravity-settings-filter.py,clean-antigravity-settings.sh,smudge-antigravity-settings.sh} "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/bin/install-dotfiles-hooks.sh" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/bin/check-dotfiles-portability.py" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/bin/skill-sources.py" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/git-hooks/"* "$DOTFILES/agent-shared/git-hooks/"
printf 'runtime\n' >"$HOME_DIR/.claude/history.jsonl"
printf 'runtime\n' >"$HOME_DIR/.codex/history.jsonl"
printf 'runtime\n' >"$HOME_DIR/.agent-shared/skills/local.txt"
# setup.sh が HOME の .gitconfig から張るリンク先。無いと Windows の git が設定を読めずに落ちる。
for gitconfig in .gitconfig.mac .gitconfig.linux .gitconfig.win .gitignore.global; do
  printf '' >"$DOTFILES/$gitconfig"
done
for dotfile in .vimrc .gvimrc .gemrc .rspec .pryrc .npmrc; do
  printf '' >"$DOTFILES/$dotfile"
done
printf '' >"$DOTFILES/hunk/config.toml"
printf '' >"$DOTFILES/nushell/config.nu"
printf '' >"$DOTFILES/nushell/env.nu"
printf '' >"$DOTFILES/herdr-core/config.unix.toml"
printf '' >"$DOTFILES/herdr-core/config.windows.toml"
printf '' >"$DOTFILES/herdr-core/hc-serve.herdr-env.conf"
cp "$REPO/herdr-app"/keys.*.json "$DOTFILES/herdr-app/"
cp -R "$REPO/herdr-app/mods" "$DOTFILES/herdr-app/"
app_home="$TMP/herdr-app-home"
persist_home=
printf 'theme = "github-dark-default"\n' >"$DOTFILES/hunk/config.toml"
printf 'theme = "old-theme"\n' >"$CONFIG_DIR/hunk/config.toml"
printf '{"local":true}\n' >"$CONFIG_DIR/hunk/state.json"
git -C "$MEMORY_DIR" init -q
git -C "$MEMORY_DIR" remote add origin git@github.com:shishi/agent-memory.git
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
    mkdir -p "$DOTFILES/wezterm" "$DOTFILES/ghostty" "$TMP/emacs"
    git -C "$TMP/emacs" init -q || exit 1
    git -C "$TMP/emacs" -c user.name=test -c user.email=test@example.invalid \
      -c commit.gpgSign=false commit --allow-empty -qm init || exit 1
    touch "$DOTFILES/ghostty/config.windows.ghostty" "$DOTFILES/ghostty/config.shared.ghostty"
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
    HERDR_APP_HOME="$app_home" LOCALAPPDATA="$TMP/localappdata" \
    REMOTE_CONTAINERS="${2:-true}" AGENT_MEMORY_DIR="${1:-$MEMORY_DIR}" \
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

memory_path=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().as_posix())' "$MEMORY_DIR")
export REAL_PYTHON="$(command -v python3)"
for interpreter in python3 python; do
  printf '#!/usr/bin/env bash\nexit 1\n' >"$TMP/bin/$interpreter"
  chmod +x "$TMP/bin/$interpreter"
done
assert "setup skips CLI settings if neither interpreter starts" run_setup
assert "Python-free setup preserves the previous settings" cmp "$agy_cli/settings.json" "$TMP/previous-settings"
assert "Python-free setup keeps the original hooks in place" grep -qx original "$agy_config/hooks.json"
assert "Python-free setup leaves the hooks backup untouched" test ! -e "$agy_config/hooks.json.back.1"
assert "Python-free setup leaves the new filter optional" test -z "$(git -C "$DOTFILES" config filter.antigravity-settings.required)"
printf '#!/usr/bin/env bash\nexec "$REAL_PYTHON" "$@"\n' >"$TMP/bin/python"
assert "setup succeeds" run_setup
rm "$TMP/bin/python3" "$TMP/bin/python"
assert "setup installs the commit guard" test -x "$DOTFILES/.git/hooks/pre-commit"
assert "setup builds the local skill sources table" test -s "$DOTFILES/.git/skill-sources.tsv"
assert "Hunk config is linked" resolves_to "$CONFIG_DIR/hunk/config.toml" "$DOTFILES/hunk/config.toml"
assert "Hunk runtime stays local" grep -qx '{"local":true}' "$CONFIG_DIR/hunk/state.json"
assert "herdr-core config is linked" resolves_to "$HERDR_CORE_CONFIG" "$HERDR_CORE_SOURCE"
assert "Herdr app replaces the existing keymap" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
if [ -n "${persist_home:-}" ]; then
  assert "Scoop persist has the new keymap for the next upgrade" resolves_to "$persist_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
  for mod in launch-codex launch-claude launch-agy; do
    assert "Herdr app has $mod main.js" resolves_to "$app_home/mods/$mod/main.js" "$DOTFILES/herdr-app/mods/launch-agent.js"
    assert "Herdr app has $mod manifest" resolves_to "$app_home/mods/$mod/mod.json" "$DOTFILES/herdr-app/mods/$mod/mod.json"
    assert "Scoop persist has $mod main.js" resolves_to "$persist_home/mods/$mod/main.js" "$DOTFILES/herdr-app/mods/launch-agent.js"
    assert "Scoop persist has $mod manifest" resolves_to "$persist_home/mods/$mod/mod.json" "$DOTFILES/herdr-app/mods/$mod/mod.json"
  done
fi
assert "Claude CLAUDE.md is linked" resolves_to "$HOME_DIR/.claude/CLAUDE.md" "$DOTFILES/claude/CLAUDE.md"
assert "Claude settings are linked" resolves_to "$HOME_DIR/.claude/settings.json" "$DOTFILES/claude/settings.json"
assert "Claude skills are linked" resolves_to "$HOME_DIR/.claude/skills" "$DOTFILES/claude/skills"
assert "Claude commands are linked" resolves_to "$HOME_DIR/.claude/commands" "$DOTFILES/claude/commands"
assert "OpenCode plugins are linked" resolves_to "$CONFIG_DIR/opencode/plugin" "$DOTFILES/opencode/plugin"
assert "Codex AGENTS.md is linked" resolves_to "$HOME_DIR/.codex/AGENTS.md" "$DOTFILES/codex/AGENTS.md"
assert "Codex config is linked" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"
assert "Codex skills are linked" resolves_to "$HOME_DIR/.codex/skills" "$DOTFILES/codex/skills"
assert "personal skills are linked" resolves_to "$HOME_DIR/.agent-shared/skills" "$DOTFILES/codex/skills"
assert "Claude runtime stays in the real home directory" test -f "$HOME_DIR/.claude/history.jsonl"
assert "Codex runtime stays in the real home directory" test -f "$HOME_DIR/.codex/history.jsonl"
assert "personal skill runtime is preserved in backup" test -f "$HOME_DIR/.agent-shared/skills.back/local.txt"
assert "Claude memory uses the canonical private repo" resolves_to "$HOME_DIR/.claude/memory" "$MEMORY_DIR"
assert "Codex memory uses the canonical private repo" resolves_to "$HOME_DIR/.codex/memory" "$MEMORY_DIR"
assert "shared memory uses the canonical private repo" resolves_to "$HOME_DIR/.agent-shared/memory" "$MEMORY_DIR"
assert "compatibility link resolves to shared tools" resolves_to "$HOME_DIR/.agents" "$HOME_DIR/.agent-shared"
assert "Antigravity uses shared instructions" resolves_to "$agy_config/AGENTS.md" "$DOTFILES/codex/AGENTS.md"
for file in GEMINI.md hooks.json skills.json; do
  assert "Antigravity uses the tracked $file" resolves_to "$agy_config/$file" "$DOTFILES/antigravity/$file"
done
manifest_skills="$agy_config/$(jq -er '.entries[0].path' "$agy_config/skills.json")"
assert "manifest resolves relative to Antigravity config" test "$manifest_skills" -ef "$HOME_DIR/.agent-shared/skills"
for skill in agent-delegation review-gate; do
  assert "manifest exposes $skill" test -f "$manifest_skills/$skill/SKILL.md"
done
for file in AGENTS.md.back GEMINI.md.back skills.json.back hooks.json.back.1; do
  assert "existing settings survive in $file" grep -qx original "$agy_config/$file"
done
assert "existing backup survives" grep -qx previous "$agy_config/hooks.json.back"
assert "setup links the CLI settings file" resolves_to "$agy_cli/settings.json" "$DOTFILES/antigravity/settings.json"
assert "setup backs up the previous CLI settings" cmp "$TMP/previous-settings" "$agy_cli/settings.json.back"
assert "live settings keep local rules, trust and model" jq -e '.model == "example" and .trustedWorkspaces == ["local"] and (.permissions.deny | index("command(local)") != null) and (.permissions.allow | index("command(inspect)") != null)' "$agy_cli/settings.json"
assert "setup replaces previous modes with shared settings" jq -e '.agentMode == "auto" and .toolPermission == "always-proceed"' "$agy_cli/settings.json"
assert "CLI history stays local" grep -qx history "$agy_cli/brain/state"
assert "setup preserves local MCP servers" cmp "$TMP/mcp-original" "$agy_config/mcp_config.json"
assert "the Antigravity filter is required" test "$(git -C "$DOTFILES" config --bool filter.antigravity-settings.required)" = true
assert "CLI can write the resolved memory repository" jq -e --arg dir "$memory_path" '.permissions.allow | index("write_file(" + $dir + ")") != null' "$agy_cli/settings.json"
public_blob=$(HOME="$HOME_DIR" XDG_STATE_HOME="$TMP/state" git -C "$DOTFILES" hash-object antigravity/settings.json)
assert "installed Git filter excludes the memory path" test "$public_blob" = "$(git hash-object --no-filters "$TMP/public-settings.json")"
assert "Antigravity config stays local" grep -qx runtime "$agy_config/config.json"
assert "Antigravity project state stays local" grep -qx state "$agy_config/projects/state"
assert "Antigravity links the generated kata plugin" resolves_to "$agy_config/plugins/kata" "$DOTFILES/agent-shared/kata/dist/antigravity"
assert "setup backs up kata outside plugin discovery" grep -qx previous "$agy_config/kata.back.1/state"
assert "setup preserves the earlier kata backup" grep -qx previous-backup "$agy_config/kata.back"
assert "the linked plugin exposes the workflow entry point" test -f "$agy_config/plugins/kata/skills/kata-mode/SKILL.md"
assert "setup preserves other Antigravity plugins" grep -qx local "$agy_config/plugins/local/state"
assert "setup synchronizes managed external skills" grep -q '^skill --help$' "$FAKE_GH_CALLS"

printf '{}\n' >"$DOTFILES/herdr-app/obsolete.json"
assert "setup accepts the installed shared memory link as its source" run_setup "$HOME_DIR/.agent-shared/memory"
assert "shared memory still reaches the private repo" resolves_to "$HOME_DIR/.agent-shared/memory" "$MEMORY_DIR"
other="$TMP/unrelated"
git clone -q "$MEMORY_DIR" "$other" || exit 1
git -C "$other" remote set-url origin https://github.com/example/agent-memory.git
assert "setup handles an unrelated repository override" run_setup "$other"
assert "unrelated repository gets no managed write grant" jq -e 'all(.permissions.allow[]; startswith("write_file(") | not)' "$agy_cli/settings.json"
for target in "$HOME_DIR/.claude/memory" "$HOME_DIR/.codex/memory" "$HOME_DIR/.agent-shared/memory"; do
  assert "unrelated origin preserves the existing link at $target" resolves_to "$target" "$MEMORY_DIR"
done
git -C "$other" remote set-url origin https://github.com/shishi/agent-memory.git
git -C "$other" remote set-url --add --push origin git@github.com:shishi/agent-memory.git
git -C "$other" remote set-url --add --push origin https://github.com/example/agent-memory.git
assert "setup handles a second, unrelated push destination" run_setup "$other"
for target in "$HOME_DIR/.claude/memory" "$HOME_DIR/.codex/memory" "$HOME_DIR/.agent-shared/memory"; do
  assert "unrelated push URL preserves the existing link at $target" resolves_to "$target" "$MEMORY_DIR"
done
assert "unrelated push destination gets no managed write grant" jq -e 'all(.permissions.allow[]; startswith("write_file(") | not)' "$agy_cli/settings.json"
ln -sfn "$DOTFILES/herdr-app/obsolete.json" "$app_home/keys.json" || exit 1
rm "$DOTFILES/herdr-app/obsolete.json"
rm "$HOME_DIR/.agent-shared/memory"
mkdir "$HOME_DIR/.agent-shared/memory"
echo local >"$HOME_DIR/.agent-shared/memory/keep"
assert "setup can rerun over a dangling keymap link" run_setup
assert "rerun preserves local MCP servers" cmp "$TMP/mcp-original" "$agy_config/mcp_config.json"
assert "rerun removes the old grant when the memory link is replaced" jq -e --arg dir "$memory_path" '.permissions.allow | index("write_file(" + $dir + ")") == null' "$agy_cli/settings.json"
assert "rerun preserves CLI history" grep -qx history "$agy_cli/brain/state"
assert "rerun keeps the CLI settings backup" test ! -e "$agy_cli/settings.json.back.1"
assert "rerun keeps correct Antigravity links without extra backups" test ! -e "$agy_config/hooks.json.back.2"
assert "rerun keeps the installed kata link without another backup" test ! -e "$agy_config/kata.back.2"
assert "rerun preserves real shared memory directory" grep -qx local "$HOME_DIR/.agent-shared/memory/keep"
assert "setup reports skipped memory link" grep -Fq "$HOME_DIR/.agent-shared/memory is a real path; skip" "$TMP/setup.log"
assert "rerun repairs a dangling keymap link" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
assert "rerun keeps Hunk config linked" resolves_to "$CONFIG_DIR/hunk/config.toml" "$DOTFILES/hunk/config.toml"
if [ ! -e "$HOME_DIR/.claude.back.1" ] && [ ! -e "$HOME_DIR/.codex.back.1" ]; then
  ok "rerun keeps correct links without extra backups"
else
  ng "rerun keeps correct links without extra backups"
fi

# 配備前から利用者が許可していた場合を、新しい CLI 設定で試す。
rm "$agy_cli/settings.json"
jq --arg dir "$memory_path" '.permissions.allow = ["write_file(" + $dir + ")"] | .permissions.deny = null' "$TMP/previous-settings" >"$agy_cli/settings.json"
mv "$HOME_DIR/.agent-shared/memory" "$TMP/local-directory"
assert "setup adopts settings containing an existing memory permission" run_setup
assert "setup does not claim the existing permission" jq -e '.memoryRule == null' "$TMP/state/antigravity-settings/local.json"
assert "setup rechecks the repository after migration" run_setup "$other"
assert "the original user permission survives" jq -e --arg dir "$memory_path" '.permissions.allow | index("write_file(" + $dir + ")") != null' "$agy_cli/settings.json"

# 既存の実ディレクトリ・誤ったリンク・壊れたリンクがあっても正しく配備できる。
rm -rf "$CONFIG_DIR/fish"
mkdir -p "$CONFIG_DIR/fish"
printf 'fish-state\n' >"$CONFIG_DIR/fish/state"
rm "$HOME_DIR/.claude/skills"
ln -s /tmp "$HOME_DIR/.claude/skills"
rm "$HOME_DIR/.claude/settings.json"
printf 'user-edited-settings\n' >"$HOME_DIR/.claude/settings.json"
rm "$HOME_DIR/.codex/config.toml"
ln -s /nonexistent-codex-config.toml "$HOME_DIR/.codex/config.toml"
run_setup
assert "real fish directory is backed up before linking" test -f "$CONFIG_DIR/fish.back/state"
assert "fish dir is linked after backup" resolves_to "$CONFIG_DIR/fish" "$DOTFILES/fish"
assert "wrong skills symlink is replaced" resolves_to "$HOME_DIR/.claude/skills" "$DOTFILES/claude/skills"
assert "wrong skills symlink is preserved as backup" test -L "$HOME_DIR/.claude/skills.back"
assert "real settings file is backed up before linking" grep -qx user-edited-settings "$HOME_DIR/.claude/settings.json.back"
assert "settings are linked after backup" resolves_to "$HOME_DIR/.claude/settings.json" "$DOTFILES/claude/settings.json"
assert "dangling codex config link is repaired" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"

rm "$app_home/keys.json"
mkdir "$app_home/keys.json"
echo local >"$app_home/keys.json/state"
mv "$HOME_DIR/.claude" "$TMP/previous-claude"
ln -s "$TMP/previous-claude" "$HOME_DIR/.claude"
echo external >"$TMP/external-history"
ln -s ../external-history "$TMP/previous-claude/external-history"
mv "$HOME_DIR/.codex" "$TMP/previous-codex"
echo local >"$HOME_DIR/.codex"
mv "$CONFIG_DIR/opencode" "$TMP/previous-opencode"
ln -s "$DOTFILES/opencode" "$CONFIG_DIR/opencode"
echo history >"$DOTFILES/opencode/history"
assert "setup succeeds with old home links and a file where a home belongs" run_setup
assert "Claude home becomes a real directory" test ! -L "$HOME_DIR/.claude"
assert "Claude runtime is available in the new home" grep -qx runtime "$HOME_DIR/.claude/history.jsonl"
assert "Claude runtime links still reach data outside the previous home" grep -qx external "$HOME_DIR/.claude/external-history"
assert "Claude settings resolve from the new home" resolves_to "$HOME_DIR/.claude/settings.json" "$DOTFILES/claude/settings.json"
assert "Codex home file is backed up" grep -qx local "$HOME_DIR/.codex.back"
assert "Codex config resolves from the new home" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"
assert "OpenCode home becomes a real directory" test ! -L "$CONFIG_DIR/opencode"
assert "OpenCode history is available in the new home" grep -qx history "$CONFIG_DIR/opencode/history"
assert "OpenCode config resolves from the new home" resolves_to "$CONFIG_DIR/opencode/opencode.json" "$DOTFILES/opencode/opencode.json"
assert "Herdr backs up a directory at the keymap path" grep -qx local "$app_home/keys.json.back.2/state"
assert "Herdr keymap resolves after backing up the directory" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
mv "$HOME_DIR/.codex" "$TMP/installed-codex"
ln -s "$DOTFILES/codex" "$HOME_DIR/.codex"
echo runtime >"$DOTFILES/codex/history.jsonl"
touch "$DOTFILES/codex/.sqlite-maintenance.lock"
mkdir "$DOTFILES/codex/thread-writer-locks" "$DOTFILES/codex/tmp"
touch "$DOTFILES/codex/tmp/old-run"
assert "setup succeeds after migrating the old homes" run_setup
assert "rerun leaves the Claude home backup alone" test ! -e "$HOME_DIR/.claude.back.1"
assert "Codex home becomes a real directory" test ! -L "$HOME_DIR/.codex"
assert "Codex runtime remains available after migrating an old checkout link" grep -qx runtime "$HOME_DIR/.codex/history.jsonl"
assert "Codex maintenance lock stays in the old home" test ! -e "$HOME_DIR/.codex/.sqlite-maintenance.lock"
assert "Codex thread writer locks stay in the old home" test ! -e "$HOME_DIR/.codex/thread-writer-locks"
assert "Codex temporary files stay in the old home" test ! -e "$HOME_DIR/.codex/tmp/old-run"
assert "Codex uses the checkout config after migrating the old link" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"
if [ -n "$persist_home" ]; then
  app_home="$TMP/previous-herdr-home"
  echo previous >"$app_home"
  echo previous >"$TMP/localappdata/noctty"
  assert "normal Windows setup handles files at the Noctty and Herdr homes" run_setup "$MEMORY_DIR" false
  assert "Noctty's previous home is backed up" grep -qx previous "$TMP/localappdata/noctty.back"
  assert "Noctty can read the Windows configuration" resolves_to "$TMP/localappdata/noctty/config.ghostty" "$DOTFILES/ghostty/config.windows.ghostty"
  assert "Herdr's previous home is backed up" grep -qx previous "$app_home.back"
  assert "Herdr can read the Windows keymap" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
fi


echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
