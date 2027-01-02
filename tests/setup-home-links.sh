#!/usr/bin/env bash
# setup.sh が端末の状態を保持し、管理対象への link を張る契約を検証する。
set -uo pipefail
# 実行したエージェントの印を消す。個人の git 設定の hook がエージェントの commit として検査しないようにする。
unset AGENT_HISTORY_DB CLAUDE_CONFIG_DIR AGENT_RECOVERY_FILE CLAUDECODE CODEX_THREAD_ID ANTIGRAVITY_AGENT ANTIGRAVITY_CONVERSATION_ID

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
unset GIT_CONFIG_PARAMETERS GIT_SSH_COMMAND GIT_SSH
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$TMP/gitconfig" GIT_CONFIG_COUNT=0

DOTFILES="$TMP/dotfiles"
HOME_DIR="$TMP/home"
CONFIG_DIR="$TMP/config"
MEMORY_DIR="$TMP/agent-memory"
mkdir -p \
  "$DOTFILES/agent-shared/bin" "$DOTFILES/agent-shared/hooks" "$DOTFILES/agent-shared/git-hooks" "$DOTFILES/agent-shared/skills" \
  "$DOTFILES/claude/agents" "$DOTFILES/claude/hooks" "$DOTFILES/claude/rules" "$DOTFILES/opencode/plugin" "$DOTFILES/codex/agents" \
  "$DOTFILES/fish" "$DOTFILES/nvim" "$DOTFILES/helix" "$DOTFILES/opencode/skills" "$DOTFILES/opencode/agent" "$DOTFILES/agent-shared/kata/dist/opencode" \
  "$DOTFILES/nushell" "$DOTFILES/herdr-core" \
  "$DOTFILES/herdr-app" "$DOTFILES/hunk" \
  "$HOME_DIR/.claude" "$HOME_DIR/.codex" "$HOME_DIR/.agent-shared/skills" \
  "$CONFIG_DIR/hunk" "$TMP/appdata" "$TMP/localappdata" "$TMP/herdr-app-home" "$MEMORY_DIR" "$TMP/bin"

printf '{}\n' >"$DOTFILES/opencode/opencode.json"
jq '{hooks:{SessionStart:[.hooks.SessionStart[] | select(any(.hooks[]; .command == "bash ~/.agent-shared/hooks/kata-entry.sh claude"))]}}' \
  "$REPO/claude/settings.json" >"$DOTFILES/claude/settings.json" || exit 1
printf '{}' >"$DOTFILES/claude/keybindings.json"
printf '#!/usr/bin/env bash\n' >"$DOTFILES/claude/statusline.sh"
cp "$SETUP" "$DOTFILES/setup.sh"
export USERPROFILE="$HOME_DIR"
case "$(uname -s)" in
  MINGW* | MSYS*)
    USERPROFILE=$(cygpath -w "$HOME_DIR") || exit 1
    # Windows PowerShell は、これが無いと作業フォルダーへキャッシュを書く。
    mkdir -p "$HOME_DIR/AppData/Local"
    ;;
esac
mkdir -p "$DOTFILES/agent-shared/hooks/lib"
cp "$REPO/agent-shared/bin/"{memory-sqlite,memory-decision,memory-collector,memory_*.py} "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/hooks/inject-memory.sh" "$DOTFILES/agent-shared/hooks/"
cp "$REPO/agent-shared/bin/smudge-claude-settings.py" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/bin/setup-kata-profile.py" "$DOTFILES/agent-shared/bin/"
cp "$REPO/agent-shared/hooks/lib/search-memory.py" "$DOTFILES/agent-shared/hooks/lib/"
cp "$REPO/agent-shared/hooks/lib/"{git_bash.py,personal_memory.py,personal_sync.py,memory_snapshot.py,memory-secret-pattern.ere} "$DOTFILES/agent-shared/hooks/lib/"
cat >"$DOTFILES/agent-shared/bin/install-memory-collector.sh" <<'EOF'
test -f "$HOME/.local/state/agent-memory/personal.active" || exit 1
test -f "$HOME/.local/state/agent-memory/history.sqlite3" || exit 1
printf '%s\n' "$1" >"$HOME/registered"
EOF
cp "$DOTFILES/claude/keybindings.json" "$HOME_DIR/.claude/"
mkdir -p "$HOME_DIR/.claude/commands" "$CONFIG_DIR/opencode/themes"
echo local >"$HOME_DIR/.claude/commands/local.md"
echo local >"$CONFIG_DIR/opencode/themes/local.json"
ln -s "$DOTFILES/agent-shared/kata/dist/opencode" "$CONFIG_DIR/opencode/kata" || exit 1
ln -s "$DOTFILES/claude/output-styles" "$HOME_DIR/.claude/output-styles"
cp "$REPO/Brewfile" "$DOTFILES/" || exit 1
cp "$REPO/.gitattributes" "$DOTFILES/"
agy_config="$HOME_DIR/.gemini/config"
mkdir -p "$agy_config/projects" "$agy_config/plugins/kata" "$agy_config/plugins/local"
echo previous >"$agy_config/plugins/kata/state"
echo previous-backup >"$agy_config/kata.back"
echo local >"$agy_config/plugins/local/state"
cp -R "$REPO/antigravity" "$DOTFILES/"
(cd "$TMP" && HOME="$HOME_DIR" bash "$REPO/agent-shared/bin/clean-antigravity-settings.sh" <"$DOTFILES/antigravity/settings.json") >"$TMP/public-settings.json" || exit 1
cp "$TMP/public-settings.json" "$DOTFILES/antigravity/settings.json"
mkdir -p "$DOTFILES/agent-shared/kata/dist/antigravity" "$agy_config/plugins/pstack"
echo previous >"$agy_config/plugins/pstack/state"
mkdir -p "$HOME_DIR/.claude/plugins" "$HOME_DIR/.codex/plugins/cache/kata-codex/kata/0.1/skills/setup-kata"
printf '%s\n' '{"version":2,"plugins":{"kata@kata-local":[],"other@local":[]}}' >"$HOME_DIR/.claude/plugins/installed_plugins.json"
echo legacy >"$HOME_DIR/.codex/plugins/cache/kata-codex/kata/0.1/skills/setup-kata/SKILL.md"
for harness in claude codex; do
  printf 'echo legacy >>"$HOME/legacy-%s-kata"\n' "$harness" >"$DOTFILES/agent-shared/bin/kata-$harness-install.sh"
done
cp "$REPO/agent-shared/AGENTS.md" "$DOTFILES/agent-shared/"
for file in config.toml hooks.json teachme-biz.config.toml g-dev.config.toml g-dev-design.config.toml g-dev-gokigen-super-express.config.toml g-dev-qa.config.toml; do
  printf '' >"$DOTFILES/codex/$file"
done
jq '{hooks:{SessionStart:[.hooks.SessionStart[] | select(any(.hooks[]; .command == "bash ~/.agent-shared/hooks/kata-entry.sh codex"))]}}' \
  "$REPO/codex/hooks.json" >"$DOTFILES/codex/hooks.json" || exit 1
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
cp "$REPO/.gitignore" "$DOTFILES/" || exit 1
scripts=agent-shared/kata/dist/codex/plugins/kata/skills/kata-mode/scripts
assert "Git ignores Kata dependencies" git -C "$DOTFILES" check-ignore -q "$scripts/node_modules/commander/package.json"
for skill in agent-delegation review-gate; do
  mkdir -p "$DOTFILES/agent-shared/skills/$skill"
  cp "$REPO/agent-shared/skills/$skill/SKILL.md" "$DOTFILES/agent-shared/skills/$skill/" || exit 1
done
cp "$REPO/agent-shared/skills/unslop.LICENSE" "$DOTFILES/agent-shared/skills/" || exit 1
cp -R "$REPO/agent-shared/skills/kata" "$DOTFILES/agent-shared/skills/" || exit 1
cp "$REPO/agent-shared/bin/kata-record.py" "$DOTFILES/agent-shared/bin/" || exit 1
instruction_paths=(codex/AGENTS.md claude/CLAUDE.md opencode/AGENTS.md)
reviewer_paths=(antigravity/plugins/dotfiles-reviewers/agents/{correctness-reviewer,spec-scope-reviewer}.md)
for path in "${instruction_paths[@]}"; do
  case "$(uname -s)" in
    MINGW* | MSYS*)
      if [ -L "$REPO/$path" ]; then
        printf %s "$(readlink "$REPO/$path")" >"$DOTFILES/$path"
      else
        cp "$REPO/$path" "$DOTFILES/$path" || exit 1
      fi
      oid=$(git -C "$DOTFILES" hash-object -w -- "$path") || exit 1
      git -C "$DOTFILES" update-index --add --cacheinfo "120000,$oid,$path" || exit 1
      ;;
    *)
      cp -P "$REPO/$path" "$DOTFILES/$path" || exit 1
      ;;
  esac
done
ln -s "$DOTFILES/codex/AGENTS.md" "$HOME_DIR/.codex/AGENTS.md"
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
for gitconfig in .gitconfig.mac .gitconfig.linux .gitconfig.win .gitignore.global; do
  printf '' >"$DOTFILES/$gitconfig"
done
case "$(uname -s)" in
  Darwin) git_source="$DOTFILES/.gitconfig.mac" ;;
  MINGW* | MSYS*) git_source="$DOTFILES/.gitconfig.win" ;;
  *) git_source="$DOTFILES/.gitconfig.linux" ;;
esac
git config --file "$git_source" example.shared yes || exit 1
if [ "${1:-}" = --memory ]; then
  printf '\357\273\277[example]\n  private = existing\n' >"$HOME_DIR/.gitconfig"
else
  ln -s "$git_source" "$HOME_DIR/.gitconfig" || exit 1
fi
home_git() { HOME="$HOME_DIR" GIT_CONFIG_GLOBAL="$HOME_DIR/.gitconfig" git config --global --includes "$@"; }
for dotfile in .vimrc .gvimrc .gemrc .rspec .pryrc .npmrc; do
  printf '' >"$DOTFILES/$dotfile"
done
printf '' >"$DOTFILES/hunk/config.toml"
printf '' >"$DOTFILES/nushell/config.nu"
printf '' >"$DOTFILES/nushell/env.nu"
printf '' >"$DOTFILES/herdr-core/config.unix.toml"
printf '' >"$DOTFILES/herdr-core/config.windows.toml"
printf '' >"$DOTFILES/herdr-core/hc-serve.herdr-env.conf"
cp "$REPO/herdr-app/settings-filter.py" "$DOTFILES/herdr-app/" || exit 1
cp "$REPO/herdr-app"/keys.*.json "$DOTFILES/herdr-app/"
cp "$REPO/herdr-app/settings.linux.json" "$DOTFILES/herdr-app/" || exit 1
printf '{"font_size":16}\n' >"$DOTFILES/herdr-app/settings.macos.json"
printf '{"font_size":17}\n' >"$DOTFILES/herdr-app/settings.windows.json"
cp -R "$REPO/herdr-app/mods" "$DOTFILES/herdr-app/"
app_home="$TMP/herdr-app-home"
persist_home=
printf 'theme = "github-dark-default"\n' >"$DOTFILES/hunk/config.toml"
printf 'theme = "old-theme"\n' >"$CONFIG_DIR/hunk/config.toml"
printf '{"local":true}\n' >"$CONFIG_DIR/hunk/state.json"
git -C "$MEMORY_DIR" init -q -b main
echo '# Index' >"$MEMORY_DIR/MEMORY.md"
echo 'personal text' >"$MEMORY_DIR/CORE.md"
git -C "$MEMORY_DIR" add MEMORY.md CORE.md
git -C "$MEMORY_DIR" remote add origin git@github.com:shishi/agent-memory.git
git -C "$MEMORY_DIR" -c user.name=test -c user.email=test@example.invalid \
  -c commit.gpgSign=false commit -qm init
git -C "$MEMORY_DIR" update-ref refs/remotes/origin/main HEAD
export FIXTURE_REMOTE="$TMP/upstream"
git clone -q "$MEMORY_DIR" "$FIXTURE_REMOTE" || exit 1
echo 'updated personal text' >"$FIXTURE_REMOTE/CORE.md"
git -C "$FIXTURE_REMOTE" -c user.name=test -c user.email=test@example.invalid -c commit.gpgSign=false commit -qam next || exit 1
cat >"$TMP/bin/fixture-ssh" <<'EOF'
#!/usr/bin/env bash
exec git-upload-pack "$FIXTURE_REMOTE"
EOF
chmod +x "$TMP/bin/fixture-ssh"
if [ "${1:-}" = --memory ]; then
  git -C "$MEMORY_DIR" config core.sshCommand fixture-ssh || exit 1
  printf '#!/usr/bin/env bash\necho "setup.sh が core.sshCommand を無視しました。" >&2\nexit 1\n' >"$TMP/bin/ssh"
else
  cat >"$TMP/bin/ssh" <<'EOF'
#!/usr/bin/env bash
[[ "$1" == -o && "$2" == StrictHostKeyChecking=accept-new ]] || exit 1
exec fixture-ssh "$@"
EOF
fi
chmod +x "$TMP/bin/ssh"
. "$REPO/tests/setup-ssh-fixture.sh" || exit 1
export GIT_SSH_VARIANT=ssh GIT_ALLOW_PROTOCOL=file:ssh
if [ "${1:-}" != --fresh-memory ]; then
  for home in .claude .codex .agent-shared; do
    ln -s "$MEMORY_DIR" "$HOME_DIR/$home/memory"
  done
fi

# 実マシンの任意 integration は fixture の対象外。
cat >"$TMP/hide-optional.sh" <<'EOF'
command() {
  if [ "${1:-}" = -v ]; then
    case "${2:-}" in claude | hunk | systemctl) return 1 ;; esac
  fi
  builtin command "$@"
}
EOF

cat >"$TMP/bin/gh" <<'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$FAKE_GH_CALLS"
case "${1:-} ${2:-}" in
  "skill --help") exit 0 ;;
  "skill install")
    name="${4%@*}"
    repo=$3
    case "$name" in */SKILL.md) name="$(basename "$(dirname "$name")")" ;; *) name="$(basename "$name")" ;; esac
    dest=""
    while [ $# -gt 0 ]; do [ "$1" = --dir ] && dest=$2; shift; done
    mkdir -p "$dest/$name"
    if [ "$repo" = cursor/plugins ] && [ "$name" = unslop ]; then
      cp "$FAKE_GH_UNSLOP" "$dest/$name/SKILL.md"
      exit $?
    fi
    printf -- '---\nname: %s\ndescription: synced\n---\n' "$name" >"$dest/$name/SKILL.md"
    exit 0 ;;
  "skill update")
    name=$3; dest=""
    while [ $# -gt 0 ]; do [ "$1" = --dir ] && dest=$2; shift; done
    if [ "${FAKE_GH_UPDATE:-}" = yes ]; then
      if [ "$name" = unslop ]; then
        cp "$FAKE_GH_UNSLOP" "$dest/$name/SKILL.md" || exit 1
      fi
      printf 'updated\n' >>"$dest/$name/SKILL.md"
    fi
    exit 0 ;;
esac
exit 1
EOF
chmod +x "$TMP/bin/gh"
export FAKE_GH_CALLS="$TMP/gh-calls"
export FAKE_GH_UNSLOP="$TMP/upstream.md"
cat >"$FAKE_GH_UNSLOP" <<'EOF'
---
disable-model-invocation: true
metadata:
    github-path: pstack/skills/unslop
    github-repo: https://github.com/cursor/plugins
name: unslop
---
Body example:
disable-model-invocation: true
EOF

mkdir -p "$DOTFILES/wezterm" "$DOTFILES/ghostty" "$TMP/emacs"
git -C "$TMP/emacs" init -q || exit 1
git -C "$TMP/emacs" -c user.name=test -c user.email=test@example.invalid \
  -c commit.gpgSign=false commit --allow-empty -qm init || exit 1
case "$(uname -s)" in
  MINGW* | MSYS*)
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
printf '{"font_size":19,"local":true}\n' >"$app_home/settings.json"
# 移行前の配備先に残る生成・管理 skill は、リンク切替前にプールへ引き継がれる。
mkdir -p "$DOTFILES/claude/skills/herdr-core" \
  "$DOTFILES/claude/skills/custom-managed" "$DOTFILES/claude/skills/single-only" \
  "$TMP/external-terminal-browser" "$TMP/external-codexonly-managed" "$TMP/old-codex-skills" \
  "$HOME_DIR/.agent-shared/skills/agentonly-managed"
printf 'custom herdr core\n' >"$DOTFILES/claude/skills/herdr-core/SKILL.md"
printf 'custom managed\n' >"$DOTFILES/claude/skills/custom-managed/SKILL.md"
: >"$DOTFILES/claude/skills/custom-managed/.dotfiles-managed-skill"
printf 'single only\n' >"$DOTFILES/claude/skills/single-only/SKILL.md"
mkdir -p "$DOTFILES/claude/skills/forksrc" "$DOTFILES/codex/skills/forksrc" "$DOTFILES/claude/skills/forksrc2"
printf 'fork claude\n' >"$DOTFILES/claude/skills/forksrc/SKILL.md"
printf 'managed codex\n' >"$DOTFILES/codex/skills/forksrc/SKILL.md"
: >"$DOTFILES/codex/skills/forksrc/.dotfiles-managed-skill"
ln -s forksrc "$DOTFILES/codex/skills/my-forksrc"
printf 'forksrc\texample/skills\tforksrc\tcodex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'fork2 claude\n' >"$DOTFILES/claude/skills/forksrc2/SKILL.md"
mkdir -p "$DOTFILES/claude/skills/review-gate"
printf 'fork review-gate\n' >"$DOTFILES/claude/skills/review-gate/SKILL.md"
printf './\t全体\thttps://example.org/review-gate-fork\n' >"$DOTFILES/claude/skills/review-gate.skill-source"
cp "$REPO/agent-shared/skills/review-gate.skill-source" "$DOTFILES/agent-shared/skills/review-gate.skill-source"
printf './\t全体\thttps://example.org/forksrc\n' >"$DOTFILES/claude/skills/forksrc.skill-source"
printf './\t全体\thttps://example.org/forksrc2\n' >"$DOTFILES/claude/skills/forksrc2.skill-source"
mkdir -p "$DOTFILES/claude/skills/z-local"
printf 'z local\n' >"$DOTFILES/claude/skills/z-local/SKILL.md"
ln -s z-local "$DOTFILES/claude/skills/a-local"
printf 'forksrc2\texample/skills\tforksrc2\tcodex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'freshsync\texample/skills\tfreshsync\tclaude,codex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'custom-managed\texample/skills\tcustom-managed\tclaude,codex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'codexonly-managed\texample/skills\tcodexonly-managed\tclaude,codex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'agentonly-managed\texample/skills\tagentonly-managed\tclaude,codex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'single-only\texample/skills\tsingle-only\tclaude\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
printf 'sharedcodex-only\texample/skills\tsharedcodex-only\tcodex\n' >>"$DOTFILES/agent-shared/managed-skills.tsv"
mkdir -p "$HOME_DIR/.agent-shared/skills/sharedcodex-only"
printf 'shared codex only\n' >"$HOME_DIR/.agent-shared/skills/sharedcodex-only/SKILL.md"
: >"$HOME_DIR/.agent-shared/skills/sharedcodex-only/.dotfiles-managed-skill"
printf 'terminal browser skill\n' >"$TMP/external-terminal-browser/SKILL.md"
ln -s "$TMP/external-terminal-browser" "$DOTFILES/claude/skills/terminal-browser"
mkdir -p "$TMP/custom-herdr-app"
printf 'custom herdr app\n' >"$TMP/custom-herdr-app/SKILL.md"
ln -s "$TMP/custom-herdr-app" "$DOTFILES/claude/skills/herdr-app"
printf 'codex only managed\n' >"$TMP/external-codexonly-managed/SKILL.md"
: >"$TMP/external-codexonly-managed/.dotfiles-managed-skill"
ln -s "$TMP/external-codexonly-managed" "$TMP/old-codex-skills/codexonly-managed"
mkdir -p "$TMP/old-codex-skills/.system" "$TMP/old-codex-skills/herdr-core"
printf 'system marker\n' >"$TMP/old-codex-skills/.system/marker.txt"
printf 'custom codex herdr\n' >"$TMP/old-codex-skills/herdr-core/SKILL.md"
ln -s "$TMP/old-codex-skills" "$HOME_DIR/.codex/skills"
printf 'agent only managed\n' >"$HOME_DIR/.agent-shared/skills/agentonly-managed/SKILL.md"
: >"$HOME_DIR/.agent-shared/skills/agentonly-managed/.dotfiles-managed-skill"
ln -s "$DOTFILES/claude/skills" "$HOME_DIR/.claude/skills"
case "$(uname -s)" in
  Darwin) HERDR_APP_KEYS_SOURCE="$DOTFILES/herdr-app/keys.macos.json" ;;
  Linux) HERDR_APP_KEYS_SOURCE="$DOTFILES/herdr-app/keys.linux.json" ;;
  *) HERDR_APP_KEYS_SOURCE="$DOTFILES/herdr-app/keys.windows.json" ;;
esac
HERDR_APP_SETTINGS_SOURCE="$DOTFILES/herdr-app/settings.${HERDR_APP_KEYS_SOURCE##*/keys.}"

local_app_data="$TMP/localappdata"
run_setup() {
  HOME="$HOME_DIR" CODEX_HOME="$TMP/other-codex" PATH="$TMP/bin:$PATH" XDG_CONFIG_HOME="$CONFIG_DIR" XDG_STATE_HOME="$TMP/state" APPDATA="$TMP/appdata" \
    HERDR_APP_HOME="$app_home" LOCALAPPDATA="$local_app_data" \
    REMOTE_CONTAINERS="${2:-false}" AGENT_MEMORY_DIR="${1:-$MEMORY_DIR}" \
    BASH_ENV="$TMP/hide-optional.sh" bash "${@:3}" "$DOTFILES/setup.sh" \
    >"$TMP/setup.log" 2>&1
}

resolves_to() {
  local actual expected
  [ -L "$1" ] || return 1
  actual="$(realpath "$1")" || return 1
  expected="$(realpath "$2")" || return 1
  [ "$actual" = "$expected" ]
}

directly_links_to() {
  [ -L "$1" ] || return 1
  [ "$(readlink "$1")" = "$2" ]
}

memory_sql() { HOME="$HOME_DIR" python3 "$DOTFILES/agent-shared/bin/memory-sqlite" "$@"; }
if [ "${1:-}" = --entries ]; then
  # Git の bin/bash.exe は自分の基本コマンドを PATH の先頭へ足すので、足場の代役を先頭へ戻す。
  printf 'PATH="%s:$PATH"\n' "$TMP/bin" >>"$TMP/hide-optional.sh"
  record() {
    # 移行した記憶は、データベースから取り出した本文で比べる。
    memory_sql checkout "$TMP/documents" >/dev/null || exit 1
    python3 - "$TMP" <<'PY'
import hashlib, os, re, sys
from pathlib import Path
root = Path(sys.argv[1])
for folder, dirs, files in os.walk(root):
    for name in sorted(dirs + files):
        path = Path(folder, name)
        relative = path.relative_to(root).as_posix()
        relative = re.sub(r"^home/\.codex/\.retired-plugins-[^/]+", "home/.codex/.retired-plugins-<random>", relative)
        # PowerShell が起動しただけで書く自分のキャッシュ
        if f"{relative}/".startswith("home/AppData/Local/Microsoft/"):
            continue
        if path.is_symlink():
            print("link", relative, os.readlink(path))
        elif path.is_dir():
            print("directory", relative)
        elif "/.git/objects/" in f"/{relative}" or relative in ("setup.log", "gh-calls"):
            continue
        # 実行のたびに時刻が変わる Git の内部と記憶の保存先は、有無だけを比べる。Git の設定と hook は中身も比べる。
        elif "/agent-memory/" in relative or "/.git/" in f"/{relative}" and not (
                relative.endswith("/.git/config") or "/.git/hooks/" in relative):
            print("file", relative)
        else:
            print("file", relative, hashlib.sha256(path.read_bytes()).hexdigest())
PY
  }
  # PowerShell は起動しただけで、このフォルダーをホームに作る。
  mkdir -p "$HOME_DIR/AppData/Roaming"
  initial=$(mktemp -d) || exit 1
  trap 'rm -rf "$TMP" "$initial"' EXIT HUP INT TERM
  cp "$REPO/setup.ps1" "$DOTFILES/setup.ps1"
  cp "$REPO/agent-shared/bin/git-bash.ps1" "$DOTFILES/agent-shared/bin/"
  # ログインシェルにも代役のコマンドを使わせる。ほかの入口はこのファイルを読まない。
  printf 'PATH="%s:$PATH"\n. "$BASH_ENV"\nunset HISTFILE\n' "$TMP/bin" >"$HOME_DIR/.bash_profile"
  cp -a "$TMP/." "$initial/before" || exit 1
  run_entry() { # $1=記録の名前 $2...=bash のオプション
    local name=$1
    shift
    find "$TMP" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    cp -a "$initial/before/." "$TMP/" || exit 1
    run_setup "$MEMORY_DIR" false "$@" || { cat "$TMP/setup.log"; exit 1; }
    cp "$TMP/setup.log" "$initial/$name.log"
    record >"$initial/listed" || exit 1
    LC_ALL=C sort "$initial/listed" >"$initial/$name"
  }
  run_entry bash
  # git-bash.exe は端末のウィンドウを開くため、同じオプションの Bash で代える。
  run_entry interactive --login -i
  # WSL の bash.exe がある System32 を先頭に置き、普段の PowerShell と同じ順にする。
  bash() { PATH="$(cygpath -S):$PATH" powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$(cygpath -w "$DOTFILES/setup.ps1")"; }
  run_entry powershell
  assert "bash setup links the agent instructions" grep -q '^link home/.claude/CLAUDE.md ' "$initial/bash"
  assert "bash setup migrates memory" grep -q '^file documents/CORE.md ' "$initial/bash"
  assert "bash setup registers the startup task" grep -q '^file home/registered ' "$initial/bash"
  same() { diff "$initial/bash" "$initial/$1" || { diff "$initial/bash.log" "$initial/$1.log"; return 1; }; }
  assert "interactive bash and bash leave the same files" same interactive
  assert "setup.ps1 and setup.sh leave the same files" same powershell
  echo "PASS=$PASS FAIL=$FAIL"
  [ "$FAIL" -eq 0 ]
  exit
fi

state="$HOME_DIR/.local/state/agent-memory"
if [ "${1:-}" = --separate-copy ]; then
  memory_sql adopt "$HOME_DIR/.agent-shared/memory" || exit 1
  git clone -q "$MEMORY_DIR" "$TMP/copy" || exit 1
  git -C "$TMP/copy" remote set-url origin "$(git -C "$MEMORY_DIR" remote get-url origin)" || exit 1
  unlink "$HOME_DIR/.claude/memory" || exit 1
  ln -s "$TMP/copy" "$HOME_DIR/.claude/memory" || exit 1
  echo edited >"$TMP/copy/CORE.md"
  run_setup || { cat "$TMP/setup.log"; exit 1; }
  assert "the adopted checkout loses its link" test ! -L "$HOME_DIR/.agent-shared/memory"
  assert "a separate checkout keeps its link" resolves_to "$HOME_DIR/.claude/memory" "$TMP/copy"
  run_setup || { cat "$TMP/setup.log"; exit 1; }
  assert "the same commit on another checkout does not authorize unlinking" resolves_to "$HOME_DIR/.claude/memory" "$TMP/copy"
  assert "an uncommitted edit survives" grep -qx edited "$TMP/copy/CORE.md"
  : >"$state/personal.active"
  ln -s "$MEMORY_DIR" "$HOME_DIR/.agent-shared/memory" || exit 1
  run_setup || { cat "$TMP/setup.log"; exit 1; }
  assert "ambiguous older links are kept together" resolves_to "$HOME_DIR/.agent-shared/memory" "$MEMORY_DIR"
  assert "an older adoption cannot distinguish another clone" resolves_to "$HOME_DIR/.claude/memory" "$TMP/copy"
  unlink "$HOME_DIR/.agent-shared/memory" || exit 1
  unlink "$HOME_DIR/.claude/memory" || exit 1
  ln -s "$TMP/copy" "$HOME_DIR/.agent-shared/memory" || exit 1
  run_setup || { cat "$TMP/setup.log"; exit 1; }
  assert "one remaining checkout is not proof of its origin" resolves_to "$HOME_DIR/.agent-shared/memory" "$TMP/copy"
  exit "$FAIL"
fi
if [ "${1:-}" = --manual-memory ]; then
  export GIT_ALLOW_PROTOCOL=file
  revision=$(git -C "$MEMORY_DIR" rev-parse main) || exit 1
  backup_dir=$(mktemp -d "$HOME_DIR/before-adopt.XXXXXXXX") || exit 1
  git -C "$MEMORY_DIR" bundle create "$backup_dir/memory.bundle" --all || exit 1
  git -C "$MEMORY_DIR" bundle verify "$backup_dir/memory.bundle" || exit 1
  head=$(git -C "$MEMORY_DIR" bundle list-heads "$backup_dir/memory.bundle" refs/heads/main) || exit 1
  test "$head" = "$revision refs/heads/main" || exit 1
  memory_sql adopt "$HOME_DIR/.agent-shared/memory" || exit 1
  memory_sql status | jq -e --arg revision "$revision" '.primary and .revision == $revision and .files == 2 and .decisions == 0' || exit 1
  mkdir "$TMP/other-directory" || exit 1
  unlink "$HOME_DIR/.claude/memory" || exit 1
  ln -s "$TMP/other-directory" "$HOME_DIR/.claude/memory" || exit 1
  run_setup "$TMP/other-directory" || { cat "$TMP/setup.log"; exit 1; }
  assert "manual adoption keeps its initial revision" test "$(memory_sql status | jq -ej .revision)" = "$revision"
  assert "manual adoption removes the shared link" test ! -L "$HOME_DIR/.agent-shared/memory"
  assert "manual adoption removes the Codex link" test ! -L "$HOME_DIR/.codex/memory"
  assert "configuration alone does not identify a migration source" resolves_to "$HOME_DIR/.claude/memory" "$TMP/other-directory"
  exit "$FAIL"
fi
if [ "${1:-}" = --fresh-memory ]; then
  export GIT_ALLOW_PROTOCOL=file
  MEMORY_DIR="$TMP/absent"
  git init -q "$TMP/other" || exit 1
  ln -s "$TMP/other" "$HOME_DIR/.codex/memory" || exit 1
  if run_setup; then echo "unknown origin treated as a fresh installation"; exit 1; fi
  test ! -e "$state/personal.active" || exit 1
  git -C "$TMP/other" remote add origin https://github.com/example/other.git || exit 1
  run_setup || { cat "$TMP/setup.log"; exit 1; }
  test ! -e "$MEMORY_DIR" || exit 1
  resolves_to "$HOME_DIR/.codex/memory" "$TMP/other" || exit 1
  test -f "$HOME_DIR/registered" || exit 1
  HOME="$HOME_DIR" python3 "$HOME_DIR/.agent-shared/bin/memory-decision" set editor --scope global <<<"Local choice" || exit 1
  revision=$(memory_sql status | jq -ej 'select(.primary) | .revision') || exit 1
  mkdir "$MEMORY_DIR" || exit 1
  ln -s "$MEMORY_DIR" "$HOME_DIR/.claude/memory" || exit 1
  run_setup || { cat "$TMP/setup.log"; exit 1; }
  resolves_to "$HOME_DIR/.claude/memory" "$MEMORY_DIR" || { echo "removed unrelated link after init"; exit 1; }
  test "$(memory_sql status | jq -ej .revision)" = "$revision" || exit 1
  HOME="$HOME_DIR" python3 "$HOME_DIR/.agent-shared/bin/memory-decision" get editor | grep -Fxq "Local choice" || exit 1
  HOME="$HOME_DIR" bash "$HOME_DIR/.agent-shared/hooks/inject-memory.sh" lookup CORE.md |
    jq -e '.hookSpecificOutput.additionalContext | contains("Local choice")' || exit 1
  exit 0
fi
if [ "${1:-}" = --memory ]; then
  revision=$(git -C "$FIXTURE_REMOTE" rev-parse HEAD) || exit 1
  os_name=$(uname -s) || exit 1
  check_documents() {
    cmp "$1/CORE.md" "$FIXTURE_REMOTE/CORE.md" &&
      cmp "$1/MEMORY.md" "$FIXTURE_REMOTE/MEMORY.md"
  }
  check_memory() {
    grep -Fxq "$os_name" "$HOME_DIR/registered" || exit 1
    rm "$HOME_DIR/registered" || exit 1
    memory_sql status | jq -e --arg rev "$revision" '.primary == true and .revision == $rev' || exit 1
    memory_sql checkout "$1" || exit 1
    check_documents "$1" || exit 1
  }
  cat >"$TMP/setup.bashrc" <<'EOF'
. "$BASH_ENV"
alias ln=false
EOF
  old_revision=$(git -C "$MEMORY_DIR" rev-parse main) || exit 1
  mkdir "$TMP/unrelated" || exit 1
  unlink "$HOME_DIR/.claude/memory" || exit 1
  ln -s "$TMP/unrelated" "$HOME_DIR/.claude/memory" || exit 1
  if GIT_ALLOW_PROTOCOL=file run_setup; then echo "accepted a failed fetch"; exit 1; fi
  grep -Fq "git fetch" "$TMP/setup.log" || { tail -8 "$TMP/setup.log"; exit 1; }
  test ! -e "$state/personal.active" || exit 1
  pending="$MEMORY_DIR/.git/memory-write-jobs/1"
  mkdir -p "$pending" || exit 1
  echo decision >"$pending/kind"
  printf '%s\0' set editor --scope global >"$pending/args"
  echo "Recovered choice" >"$pending/stdin"
  if run_setup; then echo "accepted an incomplete save"; exit 1; fi
  grep -Fxq "Recovered choice" "$pending/stdin" || exit 1
  test ! -e "$state/personal.active" || exit 1
  test "$(git -C "$MEMORY_DIR" rev-parse main)" = "$old_revision" || { echo "advanced a pending checkout"; exit 1; }
  mv "$pending" "$TMP/preserved-pending" || exit 1
  retired="$MEMORY_DIR/.git/memory-write-retirement.interrupted"
  mkdir -p "$retired/lock" || exit 1
  echo stopped >"$retired/lock/owner"
  if run_setup; then echo "accepted an unfinished lock release"; exit 1; fi
  test "$(git -C "$MEMORY_DIR" rev-parse main)" = "$old_revision" || exit 1
  mv "$retired" "$TMP/preserved-retirement" || exit 1
  grep -Fxq stopped "$TMP/preserved-retirement/lock/owner" || exit 1
  ln -s "$MEMORY_DIR" "$TMP/alias" || exit 1
  unlink "$HOME_DIR/.codex/memory" || exit 1
  ln -s "$TMP/alias" "$HOME_DIR/.codex/memory" || exit 1
  git -C "$TMP/unrelated" init -q || exit 1
  run_setup "$TMP/moved-root" false --noprofile --rcfile "$TMP/setup.bashrc" -iH || { cat "$TMP/setup.log"; exit 1; }
  check_memory "$TMP/first"
  resolves_to "$HOME_DIR/.claude/memory" "$TMP/unrelated" || exit 1
  unlink "$HOME_DIR/.claude/memory" || exit 1
  test ! -L "$HOME_DIR/.codex/memory" || { echo "indirect migration link retained"; exit 1; }
  resolves_to "$TMP/alias" "$MEMORY_DIR" || exit 1
  python3 -c 'import os, sys; os.mkdir(sys.argv[1], 0o700)' "$TMP/exchange" || exit 1
  check_sync() {
    HOME="$HOME_DIR" python3 "$HOME_DIR/.agent-shared/bin/memory-sqlite" sync-personal "$TMP/exchange" |
      jq -e '. == {"current":true}'
  }
  check_sync || exit 1
  test "$(home_git --get example.private)" = existing || exit 1
  test "$(home_git --get-all example.shared)" = yes || exit 1
  git clone -q -b main "$state/pre-switch-$revision.bundle" "$TMP/restored" || exit 1
  test "$(git -C "$TMP/restored" rev-parse HEAD)" = "$revision" || exit 1
  check_documents "$TMP/restored" || exit 1
  ln -s "$MEMORY_DIR" "$HOME_DIR/.agent-shared/memory" || exit 1
  ln -s "$TMP/restored" "$HOME_DIR/.claude/memory" || exit 1
  mv "$MEMORY_DIR" "$TMP/retired" || exit 1
  # 起動時の再実行を一度だけ止め、本文も履歴展開が有効な Bash で検査する。
  cat >"$TMP/setup.bashrc" <<'EOF'
. "$BASH_ENV"
exec() { unset -f exec; }
EOF
  LC_ALL=C HISTSIZE=0 run_setup "$MEMORY_DIR" false --noprofile --rcfile "$TMP/setup.bashrc" -iH || { cat "$TMP/setup.log"; exit 1; }
  if grep -F 'event not found' "$TMP/setup.log" >&2; then exit 1; fi
  check_memory "$TMP/interactive"
  test ! -L "$HOME_DIR/.agent-shared/memory" || { echo "migration link still present"; exit 1; }
  resolves_to "$HOME_DIR/.claude/memory" "$TMP/restored" || exit 1
  ln -s "$TMP/retired" "$HOME_DIR/.codex/memory" || exit 1
  run_setup "$TMP/retired" || { cat "$TMP/setup.log"; exit 1; }
  test ! -L "$HOME_DIR/.codex/memory" || { echo "migration link still present"; exit 1; }
  resolves_to "$HOME_DIR/.claude/memory" "$TMP/restored" || exit 1
  check_memory "$TMP/repeated"
  check_sync || exit 1
  decision="$HOME_DIR/.agent-shared/bin/memory-decision"
  HOME="$HOME_DIR" python3 "$decision" set editor --scope global <"$TMP/preserved-pending/stdin" || exit 1
  HOME="$HOME_DIR" python3 "$decision" get editor | grep -Fxq "Recovered choice" || exit 1
  exit 0
fi

memory_path=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().as_posix())' "$MEMORY_DIR")
for interpreter in python3 python; do
  printf '#!/usr/bin/env bash\nexit 1\n' >"$TMP/bin/$interpreter"
  chmod +x "$TMP/bin/$interpreter"
done
reject_setup() { ! run_setup "$@" && ! grep -q 'please reload shell' "$TMP/setup.log"; }
unslop="$DOTFILES/agent-shared/skills/unslop"
mkdir -p "$unslop"
printf 'personal note\n' >"$unslop/../notes.md"
ln -s ../notes.md "$unslop/notes.md" || exit 1
assert "setup reports missing Python" reject_setup
assert "setup leaves personal links in place" test "$unslop/notes.md" -ef "$unslop/../notes.md"
unlink "$unslop/notes.md" || exit 1
mv "$unslop/../notes.md" "$unslop/notes.md" || exit 1
mkdir "$TMP/prior-backup" || exit 1
ln -s "$TMP/prior-backup" "$HOME_DIR/.agent-shared/unslop.back" || exit 1
assert "development containers can install without personal memory" run_setup "$MEMORY_DIR" true
check_shared_skills() {
  local phase=$1 name source root manifest
  manifest="$agy_config/$(jq -ej '.entries[0].path' "$agy_config/skills.json")"
  sed -n '/^# BEGIN managed external skills$/,/^# END managed external skills$/{ /^\//p; }' "$DOTFILES/.gitignore" >"$TMP/managed-rules" || exit 1
  assert "$phase writes managed ignore rules in byte order" env LC_ALL=C sort -c "$TMP/managed-rules"
  for name in deslop unslop grill-with-docs; do
    source="$DOTFILES/agent-shared/skills/$name"
    assert "$phase manages $name in the shared pool" test -f "$source/.dotfiles-managed-skill"
    assert "$phase exposes $name from sync" grep -Fxq "name: $name" "$source/SKILL.md"
    for root in "$HOME_DIR/.claude/skills" "$HOME_DIR/.codex/skills" "$HOME_DIR/.agents/skills" "$manifest"; do
      assert "$phase shares $name with $root" test "$root/$name/SKILL.md" -ef "$source/SKILL.md"
    done
  done
  assert "$phase keeps grill-me out of the shared pool" test ! -e "$DOTFILES/agent-shared/skills/grill-me"
  for name in deslop unslop; do
    assert "$phase $name allows automatic invocation" awk '
      NR == 1 && $0 != "---" { exit 1 }
      NR > 1 && $0 == "---" { closed = 1; exit }
      tolower($0) ~ /disable-model-invocation["\047]?[[:space:]]*:[[:space:]]*true/ { exit 1 }
      END { if (!closed) exit 1 }
    ' "$DOTFILES/agent-shared/skills/$name/SKILL.md"
  done
  assert "$phase includes the unslop license" cmp "$REPO/agent-shared/skills/unslop.LICENSE" "$unslop/LICENSE"
  assert "$phase preserves files left by the old unslop" grep -Fxq 'personal note' "$HOME_DIR/.agent-shared/unslop.back.1/notes.md"
}
check_shared_skills install
assert "setup fetches grill-with-docs from its upstream path" grep -Fq 'skill install mattpocock/skills skills/engineering/grill-with-docs --dir ' "$FAKE_GH_CALLS"
assert "setup fetches standalone deslop" grep -Fq 'skill install cursor/plugins cursor-team-kit/skills/deslop/SKILL.md --dir ' "$FAKE_GH_CALLS"
assert "setup fetches standalone unslop" grep -Fq 'skill install cursor/plugins pstack/skills/unslop/SKILL.md --dir ' "$FAKE_GH_CALLS"
sed '2d' "$FAKE_GH_UNSLOP" >"$TMP/expected-unslop"
assert "setup keeps the upstream metadata and body" cmp "$TMP/expected-unslop" "$unslop/SKILL.md"
home_git example.private local || exit 1
assert "global Git writes stay outside dotfiles" test -z "$(git config --file "$git_source" --get example.private)"
assert "container setup skips migration" test ! -e "$HOME_DIR/.local/state/agent-memory/personal.active"
assert "single-host managed copy moves out of the repo before sync" test ! -e "$DOTFILES/codex/skills/forksrc"
assert "alias still reaches the migrated single-host skill" test "$HOME_DIR/.codex/skills/my-forksrc" -ef "$HOME_DIR/.codex/skills/forksrc"
assert "Python-free setup preserves the previous settings" cmp "$agy_cli/settings.json" "$TMP/previous-settings"
assert "Python-free setup keeps the original hooks in place" grep -qx original "$agy_config/hooks.json"
assert "Python-free setup leaves the hooks backup untouched" test ! -e "$agy_config/hooks.json.back.1"
assert "Python-free setup leaves the new filter optional" test -z "$(git -C "$DOTFILES" config filter.antigravity-settings.required)"
rm "$TMP/bin/python3" "$TMP/bin/python"
other="$TMP/unrelated"
git clone -q "$MEMORY_DIR" "$other" || exit 1
git -C "$other" remote set-url origin https://github.com/example/agent-memory.git
assert "setup refuses unrelated memory origin" reject_setup "$other"
git -C "$other" remote set-url origin https://github.com/shishi/agent-memory.git
git -C "$other" remote set-url --add --push origin git@github.com:shishi/agent-memory.git
git -C "$other" remote set-url --add --push origin https://github.com/example/agent-memory.git
assert "setup refuses unrelated push URL" reject_setup "$other"
echo edit >"$MEMORY_DIR/local"
assert "setup refuses unsaved edits" reject_setup
assert "unsaved file survives" grep -qx edit "$MEMORY_DIR/local"
assert "failed adoption retains links" resolves_to "$HOME_DIR/.agent-shared/memory" "$MEMORY_DIR"
assert "failure does not activate" test ! -e "$state/personal.active"
rm "$MEMORY_DIR/local"
FAKE_GH_UPDATE=yes assert "setup succeeds" run_setup
check_shared_skills resync
printf 'updated\n' >>"$TMP/expected-unslop"
assert "updates keep the upstream metadata and body" cmp "$TMP/expected-unslop" "$unslop/SKILL.md"
for name in deslop unslop grill-with-docs; do
  assert "setup updates $name on rerun" grep -Fxq updated "$DOTFILES/agent-shared/skills/$name/SKILL.md"
done
assert "setup keeps private Git settings" test "$(home_git --get example.private)" = local
assert "setup includes shared Git settings once" test "$(home_git --get-all example.shared)" = yes
since() { HOME="$HOME_DIR" CODEX_HOME="$TMP/other-codex" python3 "$DOTFILES/agent-shared/bin/memory-collector" status | jq -ej 'select(.enabled and .failed==0) | .since'; }
assert "setup calls the startup installer" grep -Fxq "$(uname -s)" "$HOME_DIR/registered"
assert "personal SQLite is readable" memory_sql checkout "$TMP/readback"
assert "adoption preserves personal text" cmp "$TMP/readback/CORE.md" "$FIXTURE_REMOTE/CORE.md"
baseline=$(since) || exit 1
assert "setup installs the commit guard" test -x "$DOTFILES/.git/hooks/pre-commit"
assert "setup builds the local skill sources table" test -s "$DOTFILES/.git/skill-sources.tsv"
assert "Hunk config is linked" resolves_to "$CONFIG_DIR/hunk/config.toml" "$DOTFILES/hunk/config.toml"
assert "Hunk runtime stays local" grep -qx '{"local":true}' "$CONFIG_DIR/hunk/state.json"
assert "herdr-core config is linked" resolves_to "$HERDR_CORE_CONFIG" "$HERDR_CORE_SOURCE"
assert "Herdr app replaces the existing keymap" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
assert "Herdr uses the OS settings directly" resolves_to "$app_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
printf '{"zoom":1.4}\n' >"$app_home/settings.json"
assert "Herdr writes to the OS file" grep -Fxq '{"zoom":1.4}' "$HERDR_APP_SETTINGS_SOURCE"
assert "Herdr keeps displaced settings" jq -e '.font_size == 19' "$app_home/settings.json.back"
assert "Herdr uses the privacy filter" test "$(git -C "$DOTFILES" check-attr filter -- "herdr-app/${HERDR_APP_SETTINGS_SOURCE##*/}")" = "herdr-app/${HERDR_APP_SETTINGS_SOURCE##*/}: filter: herdr-settings"
if [ -n "$persist_home" ]; then
  assert "Scoop persist points at the same settings" resolves_to "$persist_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
  assert "Scoop persist has the new keymap for the next upgrade" resolves_to "$persist_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
  for mod in launch-codex launch-claude launch-agy; do
    assert "Herdr app has $mod main.js" resolves_to "$app_home/mods/$mod/main.js" "$DOTFILES/herdr-app/mods/launch-agent.js"
    assert "Herdr app has $mod manifest" resolves_to "$app_home/mods/$mod/mod.json" "$DOTFILES/herdr-app/mods/$mod/mod.json"
    assert "Scoop persist has $mod main.js" resolves_to "$persist_home/mods/$mod/main.js" "$DOTFILES/herdr-app/mods/launch-agent.js"
    assert "Scoop persist has $mod manifest" resolves_to "$persist_home/mods/$mod/mod.json" "$DOTFILES/herdr-app/mods/$mod/mod.json"
  done
fi
for path in "${instruction_paths[@]}"; do
  assert "checkout $path shares the instructions" resolves_to "$DOTFILES/$path" "$DOTFILES/agent-shared/AGENTS.md"
done
assert "Claude CLAUDE.md is linked" directly_links_to "$HOME_DIR/.claude/CLAUDE.md" "$DOTFILES/agent-shared/AGENTS.md"
assert "Claude settings are linked" resolves_to "$HOME_DIR/.claude/settings.json" "$DOTFILES/claude/settings.json"
assert "Claude skills are linked" test -f "$HOME_DIR/.claude/skills/review-gate/SKILL.md"
assert "local commands stay available" grep -qx local "$HOME_DIR/.claude/commands/local.md"
assert "local themes stay available" grep -qx local "$CONFIG_DIR/opencode/themes/local.json"
assert "retired output styles link is removed" test ! -L "$HOME_DIR/.claude/output-styles"
assert "identical keybindings need no backup" test ! -e "$HOME_DIR/.claude/keybindings.json.back"
assert "identical keybindings are linked" resolves_to "$HOME_DIR/.claude/keybindings.json" "$DOTFILES/claude/keybindings.json"
assert "directing an existing instruction link needs no backup" test ! -L "$HOME_DIR/.codex/AGENTS.md.back"
assert "Claude rules are linked" resolves_to "$HOME_DIR/.claude/rules" "$DOTFILES/claude/rules"
assert "OpenCode reads the shared instructions" directly_links_to "$CONFIG_DIR/opencode/AGENTS.md" "$DOTFILES/agent-shared/AGENTS.md"
assert "OpenCode plugins are linked" resolves_to "$CONFIG_DIR/opencode/plugin" "$DOTFILES/opencode/plugin"
assert "OpenCode no longer exposes the managed legacy kata" test ! -L "$CONFIG_DIR/opencode/kata"
for harness in claude codex; do
  assert "setup leaves the legacy $harness kata installer inactive" test ! -e "$HOME_DIR/legacy-$harness-kata"
done
assert "Codex AGENTS.md is linked" directly_links_to "$HOME_DIR/.codex/AGENTS.md" "$DOTFILES/agent-shared/AGENTS.md"
assert "Codex config is linked" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"
assert "Codex skills are linked" test -f "$HOME_DIR/.codex/skills/review-gate/SKILL.md"
assert "personal skills are linked" resolves_to "$HOME_DIR/.agent-shared/skills" "$DOTFILES/agent-shared/skills"
assert "custom herdr-core copy stays readable from the claude farm" grep -Fxq 'custom herdr core' "$HOME_DIR/.claude/skills/herdr-core/SKILL.md"
assert "custom herdr-core copy does not enter the pool" bash -c '! grep -Fxq "custom herdr core" "$1" 2>/dev/null' bash "$DOTFILES/agent-shared/skills/herdr-core/SKILL.md"
assert "custom herdr-app link stays readable from the claude farm" grep -Fxq 'custom herdr app' "$HOME_DIR/.claude/skills/herdr-app/SKILL.md"
assert "custom codex herdr-core stays readable from the codex farm" grep -Fxq 'custom codex herdr' "$HOME_DIR/.codex/skills/herdr-core/SKILL.md"
assert "setup migrates previously managed skills into the pool" test -f "$HOME_DIR/.claude/skills/custom-managed/.dotfiles-managed-skill"
assert "setup migrates manifest-registered skills of any name into the pool" grep -Fxq 'custom managed' "$HOME_DIR/.claude/skills/custom-managed/SKILL.md"
assert "setup migrates the terminal-browser link into the pool" test -f "$HOME_DIR/.claude/skills/terminal-browser/SKILL.md"
assert "setup materializes a linked managed skill into the pool" bash -c 'test -d "$1" && test ! -L "$1"' bash "$DOTFILES/agent-shared/skills/codexonly-managed"
assert "previously codex-only managed skill is readable from the pool" test -f "$HOME_DIR/.codex/skills/codexonly-managed/SKILL.md"
assert "setup migrates skills that only existed under .agent-shared/skills" test -f "$HOME_DIR/.claude/skills/agentonly-managed/SKILL.md"
assert "single-host registered skills are not migrated into the pool" test ! -e "$DOTFILES/agent-shared/skills/single-only"
assert "single-host skill body stays readable from its own host" test -f "$HOME_DIR/.claude/skills/single-only/SKILL.md"
assert "single-host skill is not exposed to the other host" test ! -e "$HOME_DIR/.codex/skills/single-only"
assert "codex-only skill from the old shared dir reaches the codex farm" test -f "$HOME_DIR/.codex/skills/sharedcodex-only/SKILL.md"
assert "codex-only skill from the old shared dir stays out of the pool" test ! -e "$DOTFILES/agent-shared/skills/sharedcodex-only"
assert "codex-only skill is not exposed to Claude Code" test ! -e "$HOME_DIR/.claude/skills/sharedcodex-only"
assert "codex farm receives the codex managed copy, not the claude fork" grep -Fxq 'managed codex' "$HOME_DIR/.codex/skills/forksrc/SKILL.md"
assert "codex farm copy keeps its managed marker" test -f "$HOME_DIR/.codex/skills/forksrc/.dotfiles-managed-skill"
assert "claude fork copy stays readable from the claude farm" grep -Fxq 'fork claude' "$HOME_DIR/.claude/skills/forksrc/SKILL.md"
assert "same-name claude fork stays readable from the farm" grep -Fxq 'fork review-gate' "$HOME_DIR/.claude/skills/review-gate/SKILL.md"
assert "same-name fork provenance replaces the pool link" grep -Fq 'https://example.org/review-gate-fork' "$HOME_DIR/.claude/skills/review-gate.skill-source"
assert "codex keeps the pool review-gate" test "$HOME_DIR/.codex/skills/review-gate/SKILL.md" -ef "$DOTFILES/agent-shared/skills/review-gate/SKILL.md"
assert "claude fork provenance moves with the fork copy" test -f "$HOME_DIR/.claude/skills/forksrc.skill-source"
assert "claude-only fork copy is preserved for claude when codex has no copy" grep -Fxq 'fork2 claude' "$HOME_DIR/.claude/skills/forksrc2/SKILL.md"
assert "codex does not receive the claude fork copy" bash -c '! grep -Fxq "fork2 claude" "$1" 2>/dev/null' bash "$HOME_DIR/.codex/skills/forksrc2/SKILL.md"
assert "skill installed by sync on first setup reaches codex" test -f "$HOME_DIR/.codex/skills/freshsync/SKILL.md"
assert "skill installed by sync on first setup reaches claude" test -f "$HOME_DIR/.claude/skills/freshsync/SKILL.md"
assert "host farm links pool skills" test -f "$HOME_DIR/.claude/skills/review-gate/SKILL.md"
assert "setup never installs Codex builtins" test ! -e "$HOME_DIR/.codex/skills/.system"
assert "original builtins remain with the old directory" grep -qx 'system marker' "$TMP/old-codex-skills/.system/marker.txt"
assert "no unused Codex backup directory" test ! -e "$HOME_DIR/.codex/skills.back.d"
pool="$DOTFILES/agent-shared/skills"
farm="$HOME_DIR/.claude/skills"
mkdir -p "$pool/agent-delegation/references" || exit 1
ln -s "$pool/review-gate" "$farm/my-review" || exit 1
ln -s "$pool/agent-delegation/references" "$farm/references" || exit 1
assert "setup rerun keeps a user alias link in the farm" run_setup
assert "user alias link in the farm is preserved" directly_links_to "$farm/my-review" "$pool/review-gate"
assert "user subdir link in the farm is preserved" directly_links_to "$farm/references" "$pool/agent-delegation/references"
ln -s "$pool/gone-skill" "$farm/gone-skill" || exit 1
# gh skill --help を失敗させ、managed 同期の掃除に頼らず setup 自身の掃除で消えることを確かめる。
mv "$TMP/bin/gh" "$TMP/bin/gh.real"
printf '#!/usr/bin/env bash\nexit 1\n' >"$TMP/bin/gh"
chmod +x "$TMP/bin/gh"
assert "setup rerun runs over a dangling farm link" run_setup
mv "$TMP/bin/gh.real" "$TMP/bin/gh"
assert "dangling same-name farm link is cleaned up" bash -c 'test ! -L "$1"' bash "$HOME_DIR/.claude/skills/gone-skill"
mkdir -p "$DOTFILES/agent-shared/skills/adr"
cp "$REPO/agent-shared/skills/adr/SKILL.md" "$DOTFILES/agent-shared/skills/adr/"
ln -s "$DOTFILES/codex/skills/adr" "$HOME_DIR/.claude/skills/adr"
assert "setup rerun runs over a dangling legacy farm link" run_setup
assert "dangling legacy farm link is replaced with the pool link" \
  bash -c '[ "$(readlink "$1")" = "$2" ]' bash "$HOME_DIR/.claude/skills/adr" "$DOTFILES/agent-shared/skills/adr"
mkdir -p "$TMP/exttb/parent" || exit 1
ln -s "$TMP/exttb/parent" "$pool/linked-parent" || exit 1
ln -s "$pool/linked-parent/../gone-skill" "$farm/gone-skill" || exit 1
user_target=$(readlink "$farm/gone-skill") || exit 1
assert "setup rerun runs over a user link through a pool symlink parent" run_setup
assert "user link through a pool symlink parent is preserved" directly_links_to "$farm/gone-skill" "$user_target"
unlink "$pool/linked-parent" || exit 1
assert "setup rerun runs after the intermediate pool link is removed" run_setup
assert "user link through a removed pool symlink parent is preserved" directly_links_to "$farm/gone-skill" "$user_target"
assert "Claude runtime stays in the real home directory" test -f "$HOME_DIR/.claude/history.jsonl"
assert "Codex runtime stays in the real home directory" test -f "$HOME_DIR/.codex/history.jsonl"
assert "personal skill runtime is preserved in backup" test -f "$HOME_DIR/.agent-shared/skills.back/local.txt"
for home in .claude .codex .agent-shared; do
  assert "no legacy link in $home" test ! -L "$HOME_DIR/$home/memory"
done
assert "collection boundary survives setup" test "$baseline" = "$(since)"
assert "compatibility link resolves to shared tools" resolves_to "$HOME_DIR/.agents" "$HOME_DIR/.agent-shared"
assert "setup exposes the shared validation recorder" env HOME="$HOME_DIR" python3 "$HOME_DIR/.agent-shared/bin/kata-record.py" --help
assert "Claude keeps unrelated registrations" jq -e '.plugins == {"other@local":[]}' "$HOME_DIR/.claude/plugins/installed_plugins.json"
assert "Codex cannot discover cached setup-kata" test ! -e "$HOME_DIR/.codex/plugins/cache/kata-codex"
assert "Antigravity retires pstack" test ! -e "$agy_config/plugins/pstack"
assert "Antigravity keeps previous pstack data" grep -qx previous "$agy_config/pstack.back/state"
assert "Antigravity uses shared instructions" directly_links_to "$agy_config/AGENTS.md" "$DOTFILES/agent-shared/AGENTS.md"
assert "Antigravity hook adapter is linked" resolves_to "$agy_config/hooks" "$DOTFILES/antigravity/hooks"
for file in GEMINI.md hooks.json skills.json; do
  assert "Antigravity uses the tracked $file" resolves_to "$agy_config/$file" "$DOTFILES/antigravity/$file"
done
manifest_skills="$agy_config/$(jq -ej '.entries[0].path' "$agy_config/skills.json")"
assert "manifest resolves relative to Antigravity config" test "$manifest_skills" -ef "$HOME_DIR/.agent-shared/skills"
for skill in agent-delegation kata review-gate; do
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
assert "setup sets the agy prompt history limit to zero" jq -e '.historySize == 0' "$agy_cli/settings.json"
assert "CLI history stays local" grep -qx history "$agy_cli/brain/state"
assert "setup preserves local MCP servers" cmp "$TMP/mcp-original" "$agy_config/mcp_config.json"
assert "the Antigravity filter is required" test "$(git -C "$DOTFILES" config --bool filter.antigravity-settings.required)" = true
assert "no legacy write permission" jq -e --arg dir "$memory_path" '.permissions.allow | index("write_file(" + $dir + ")") == null' "$agy_cli/settings.json"
public_blob=$(HOME="$HOME_DIR" XDG_STATE_HOME="$TMP/state" git -C "$DOTFILES" hash-object antigravity/settings.json)
assert "installed Git filter excludes the memory path" test "$public_blob" = "$(git hash-object --no-filters "$TMP/public-settings.json")"
assert "Antigravity config stays local" grep -qx runtime "$agy_config/config.json"
assert "Antigravity project state stays local" grep -qx state "$agy_config/projects/state"
assert "Antigravity links the reviewers plugin" resolves_to "$agy_config/plugins/dotfiles-reviewers" "$DOTFILES/antigravity/plugins/dotfiles-reviewers"
assert "setup backs up kata outside plugin discovery" grep -qx previous "$agy_config/kata.back.1/state"
assert "setup preserves the earlier kata backup" grep -qx previous-backup "$agy_config/kata.back"
assert "setup retires the old plugin path" test ! -e "$agy_config/plugins/kata"
assert "the linked plugin has no legacy workflow skill" test ! -e "$agy_config/plugins/dotfiles-reviewers/skills/kata-mode/SKILL.md"
for path in "${reviewer_paths[@]}"; do
  assert "Antigravity can read ${path##*/}" cmp "$agy_config/${path#antigravity/}" "$REPO/$path"
done
assert "setup preserves other Antigravity plugins" grep -qx local "$agy_config/plugins/local/state"
assert "setup synchronizes managed external skills" grep -q '^skill --help$' "$FAKE_GH_CALLS"

printf '{}\n' >"$DOTFILES/herdr-app/obsolete.json"
legacy_plugin="$DOTFILES/agent-shared/kata/dist/antigravity"
rm -f "$agy_config/plugins/kata"
ln -s "$legacy_plugin" "$agy_config/plugins/kata" || exit 1
assert "SQLite setup ignores unrelated Git overrides" run_setup "$other"
assert "setup retires the generated legacy plugin link" test ! -L "$agy_config/plugins/kata"
assert "the old generated plugin remains available outside discovery" resolves_to "$agy_config/kata.back.2" "$legacy_plugin"
assert "unrelated repository gets no managed write grant" jq -e 'all(.permissions.allow[]; startswith("write_file(") | not)' "$agy_cli/settings.json"
ln -sfn "$DOTFILES/herdr-app/obsolete.json" "$app_home/keys.json" || exit 1
rm "$DOTFILES/herdr-app/obsolete.json"
mkdir "$HOME_DIR/.agent-shared/memory"
echo local >"$HOME_DIR/.agent-shared/memory/keep"
mkdir -p "$TMP/local-opencode-kata"
echo local >"$TMP/local-opencode-kata/state"
rm -f "$CONFIG_DIR/opencode/kata"
ln -s "$TMP/local-opencode-kata" "$CONFIG_DIR/opencode/kata" || exit 1
assert "setup can rerun over a dangling keymap link" run_setup
assert "setup preserves a user-managed OpenCode kata path" grep -qx local "$CONFIG_DIR/opencode/kata/state"
assert "rerun preserves local MCP servers" cmp "$TMP/mcp-original" "$agy_config/mcp_config.json"
assert "rerun removes the old grant when the memory link is replaced" jq -e --arg dir "$memory_path" '.permissions.allow | index("write_file(" + $dir + ")") == null' "$agy_cli/settings.json"
assert "rerun preserves CLI history" grep -qx history "$agy_cli/brain/state"
assert "rerun keeps prompt history disabled" jq -e '.historySize == 0' "$agy_cli/settings.json"
assert "rerun keeps the CLI settings backup" test ! -e "$agy_cli/settings.json.back.1"
assert "rerun keeps correct Antigravity links without extra backups" test ! -e "$agy_config/hooks.json.back.2"
assert "rerun keeps the reviewers plugin link without a backup" test ! -e "$agy_config/dotfiles-reviewers.back"
assert "rerun makes no further legacy plugin backups" test ! -e "$agy_config/kata.back.3"
assert "rerun preserves real shared memory directory" grep -qx local "$HOME_DIR/.agent-shared/memory/keep"
assert "setup keeps SQLite active" test -f "$state/personal.active"
assert "rerun repairs a dangling keymap link" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
assert "setup preserves Herdr edits" grep -Fxq '{"zoom":1.4}' "$app_home/settings.json"
assert "rerun keeps Herdr settings linked" resolves_to "$app_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
assert "rerun avoids redundant Herdr backups" test ! -e "$app_home/settings.json.back.1"
assert "rerun keeps Hunk config linked" resolves_to "$CONFIG_DIR/hunk/config.toml" "$DOTFILES/hunk/config.toml"
if [ ! -e "$HOME_DIR/.claude.back.1" ] && [ ! -e "$HOME_DIR/.codex.back.1" ]; then
  ok "rerun keeps correct links without extra backups"
else
  ng "rerun keeps correct links without extra backups"
fi

rm "$HOME_DIR/.agents"
mkdir -p "$HOME_DIR/.agents"
ln -s "$HOME_DIR/.agent-shared/bin" "$HOME_DIR/.agents/bin"
ln -s "$HOME_DIR/.agent-shared/hooks" "$HOME_DIR/.agents/hooks"
ln -s "$HOME_DIR/.agent-shared/skills" "$HOME_DIR/.agents/skills"
assert "setup replaces a legacy-only .agents directory with the whole link" run_setup
assert "legacy .agents becomes the compatibility link" resolves_to "$HOME_DIR/.agents" "$HOME_DIR/.agent-shared"
rm "$HOME_DIR/.agents"
mkdir -p "$HOME_DIR/.agents/skills/local-review"
printf 'keep\n' >"$HOME_DIR/.agents/keep.txt"
printf 'junk\n' >"$HOME_DIR/.agents/skills/junk.txt"
printf 'local review\n' >"$HOME_DIR/.agents/skills/local-review/SKILL.md"
ln -s "$DOTFILES/claude/skills/deslop" "$HOME_DIR/.agents/skills/deslop"
mkdir -p "$DOTFILES/codex/skills"
cp -R "$DOTFILES/agent-shared/skills/grilling" "$DOTFILES/codex/skills/grilling" || exit 1
ln -s "$DOTFILES/codex/skills/grilling" "$HOME_DIR/.agents/skills/my-grilling"
ln -s "$DOTFILES/codex/skills/gone-parent/review-gate" "$HOME_DIR/.agents/skills/review-gate"
assert "setup runs over a real .agents directory" run_setup
assert "an alias under .agents keeps its managed source" test -f "$HOME_DIR/.agents/skills/my-grilling/SKILL.md"
assert "real .agents keeps other files" test -f "$HOME_DIR/.agents/keep.txt"
assert "real .agents local skill stays readable" test -f "$HOME_DIR/.agents/skills/local-review/SKILL.md"
assert "real .agents also reaches pool skills" test -f "$HOME_DIR/.agents/skills/review-gate/SKILL.md"
assert "real .agents bin link reaches shared tools" resolves_to "$HOME_DIR/.agents/bin" "$HOME_DIR/.agent-shared/bin"
assert "real .agents hooks link reaches shared tools" resolves_to "$HOME_DIR/.agents/hooks" "$HOME_DIR/.agent-shared/hooks"
assert "previous .agents skills files stay in place" test -f "$HOME_DIR/.agents/skills/junk.txt"
assert "stale managed link under .agents/skills is replaced with the pool link" \
  bash -c '[ "$(readlink "$1")" = "$2" ]' bash "$HOME_DIR/.agents/skills/deslop" "$HOME_DIR/.agent-shared/skills/deslop"
assert "dangling legacy link under .agents/skills is replaced with the pool link" \
  bash -c '[ "$(readlink "$1")" = "$2" ]' bash "$HOME_DIR/.agents/skills/review-gate" "$HOME_DIR/.agent-shared/skills/review-gate"
rm -rf "$HOME_DIR/.agents"
mkdir -p "$HOME_DIR/.agents/skills"
printf 'junk2\n' >"$HOME_DIR/.agents/skills/junk2.txt"
ln -s "$DOTFILES/codex/skills/gone-parent/review-gate" "$HOME_DIR/.agents/skills/review-gate"
ln -s "$HOME_DIR/.agent-shared/bin" "$HOME_DIR/.agents/bin"
ln -s "$HOME_DIR/.agent-shared/hooks" "$HOME_DIR/.agents/hooks"
assert "setup runs over .agents with only legacy links and a real skills directory" run_setup
assert ".agents stays a real directory when skills is a real directory" bash -c 'test -d "$1" && test ! -L "$1"' bash "$HOME_DIR/.agents"
assert ".agents bin link is maintained beside a real skills directory" resolves_to "$HOME_DIR/.agents/bin" "$HOME_DIR/.agent-shared/bin"
assert ".agents hooks link is maintained beside a real skills directory" resolves_to "$HOME_DIR/.agents/hooks" "$HOME_DIR/.agent-shared/hooks"
assert ".agents skills reach the pool beside legacy links" test -f "$HOME_DIR/.agents/skills/review-gate/SKILL.md"
assert "previous real skills directory files stay in place" test -f "$HOME_DIR/.agents/skills/junk2.txt"
assert "dangling legacy link with a missing parent is replaced with the pool link" \
  bash -c '[ "$(readlink "$1")" = "$2" ]' bash "$HOME_DIR/.agents/skills/review-gate" "$HOME_DIR/.agent-shared/skills/review-gate"
rm -rf "$HOME_DIR/.agents"
mkdir "$HOME_DIR/.agents"
printf 'private\n' >"$HOME_DIR/.agents/..private"
ln -s "$HOME_DIR/.agent-shared/bin" "$HOME_DIR/.agents/bin"
ln -s "$HOME_DIR/.agent-shared/hooks" "$HOME_DIR/.agents/hooks"
ln -s "$HOME_DIR/.agent-shared/skills" "$HOME_DIR/.agents/skills"
assert "setup runs over .agents with a dotdot-prefixed file" run_setup
assert "dotdot-prefixed file is preserved" test -f "$HOME_DIR/.agents/..private"
assert ".agents stays real beside a dotdot-prefixed file" bash -c 'test -d "$1" && test ! -L "$1"' bash "$HOME_DIR/.agents"
assert ".agents bin link is maintained beside a dotdot-prefixed file" resolves_to "$HOME_DIR/.agents/bin" "$HOME_DIR/.agent-shared/bin"
assert ".agents hooks link is maintained beside a dotdot-prefixed file" resolves_to "$HOME_DIR/.agents/hooks" "$HOME_DIR/.agent-shared/hooks"
assert ".agents skills link reaches the pool beside a dotdot-prefixed file" resolves_to "$HOME_DIR/.agents/skills" "$HOME_DIR/.agent-shared/skills"
rm "$HOME_DIR/.claude/skills/deslop"
mkdir "$HOME_DIR/.claude/skills/deslop"
printf 'stale deslop\n' >"$HOME_DIR/.claude/skills/deslop/SKILL.md"
: >"$HOME_DIR/.claude/skills/deslop/.dotfiles-managed-skill"
assert "setup rerun runs over a real managed copy in the farm" run_setup
assert "migrated managed copy becomes a pool link" test -L "$HOME_DIR/.claude/skills/deslop"
assert "previous managed copy is preserved in backup" test -f "$HOME_DIR/.claude/skills.back.d/deslop/SKILL.md"
printf 'custom review-gate\n' >"$HOME_DIR/.claude/skills/review-gate/SKILL.md"
rm -rf "$HOME_DIR/.claude/skills/single-only"
grep -v '^single-only[[:space:]]' "$DOTFILES/agent-shared/managed-skills.tsv" >"$TMP/manifest-no-single"
mv "$TMP/manifest-no-single" "$DOTFILES/agent-shared/managed-skills.tsv"
assert "setup rerun keeps the farm for migrated forks alone" run_setup
assert "claude fork stays readable after rerun without single-host records" grep -Fxq 'fork claude' "$HOME_DIR/.claude/skills/forksrc/SKILL.md"
assert "claude-only fork stays readable after rerun without single-host records" grep -Fxq 'fork2 claude' "$HOME_DIR/.claude/skills/forksrc2/SKILL.md"
assert "same-name custom copy stays readable after rerun" grep -Fxq 'custom review-gate' "$HOME_DIR/.claude/skills/review-gate/SKILL.md"
assert "same-name custom copy stays a real directory" bash -c 'test -d "$1" && test ! -L "$1"' bash "$HOME_DIR/.claude/skills/review-gate"
assert "alias link to a migrated local skill stays readable" grep -Fxq 'z local' "$HOME_DIR/.claude/skills/a-local/SKILL.md"
assert "alias link is repointed at the migrated copy" \
  bash -c '[ "$(readlink "$1")" = "$2" ]' bash "$HOME_DIR/.claude/skills/a-local" "$HOME_DIR/.claude/skills/z-local"
assert "forksrc2 provenance moves with the fork copy" test -f "$HOME_DIR/.claude/skills/forksrc2.skill-source"

# 配備前から利用者が許可していた場合を、新しい CLI 設定で試す。
rm "$agy_cli/settings.json"
jq --arg dir "$memory_path" '.permissions.allow = ["write_file(" + $dir + ")"] | .permissions.deny = null' "$TMP/previous-settings" >"$agy_cli/settings.json"
mv "$HOME_DIR/.agent-shared/memory" "$TMP/local-directory"
assert "setup adopts settings containing an existing memory permission" run_setup
assert "setup does not claim the existing permission" jq -e '.memoryRule == null' "$TMP/state/antigravity-settings/local.json"
assert "setup preserves permissions after migration" run_setup "$other"
assert "the original user permission survives" jq -e --arg dir "$memory_path" '.permissions.allow | index("write_file(" + $dir + ")") != null' "$agy_cli/settings.json"

# 既存の実ディレクトリ・誤ったリンク・壊れたリンクがあっても正しく配備できる。
rm -rf "$CONFIG_DIR/fish"
mkdir -p "$CONFIG_DIR/fish"
printf 'fish-state\n' >"$CONFIG_DIR/fish/state"
rm -rf "$HOME_DIR/.claude/skills"
ln -s /tmp "$HOME_DIR/.claude/skills"
rm "$HOME_DIR/.claude/settings.json"
printf 'user-edited-settings\n' >"$HOME_DIR/.claude/settings.json"
rm "$HOME_DIR/.codex/config.toml"
ln -s /nonexistent-codex-config.toml "$HOME_DIR/.codex/config.toml"
run_setup
assert "real fish directory is backed up before linking" test -f "$CONFIG_DIR/fish.back/state"
assert "fish dir is linked after backup" resolves_to "$CONFIG_DIR/fish" "$DOTFILES/fish"
assert "wrong skills symlink is replaced" test -f "$HOME_DIR/.claude/skills/review-gate/SKILL.md"
assert "wrong skills symlink is preserved as backup" test -L "$HOME_DIR/.claude/skills.back"
assert "real settings file is backed up before linking" grep -qx user-edited-settings "$HOME_DIR/.claude/settings.json.back"
assert "settings are linked after backup" resolves_to "$HOME_DIR/.claude/settings.json" "$DOTFILES/claude/settings.json"
assert "dangling codex config link is repaired" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"

for host in claude codex; do
  case "$host" in
    claude) filename=settings.json ;;
    codex) filename=hooks.json ;;
  esac
  profile="$TMP/linked-$host"
  mkdir -p "$profile"
  cp "$DOTFILES/$host/$filename" "$TMP/before-$host"
  ln -s "$DOTFILES/$host/$filename" "$profile/$filename" || exit 1
  python3 "$DOTFILES/agent-shared/bin/setup-kata-profile.py" "$host" "$profile" || exit 1
  assert "a custom $host link leaves the shared settings unchanged" cmp "$TMP/before-$host" "$DOTFILES/$host/$filename"
done

mkdir -p "$TMP/custom-home"
CLAUDE_CONFIG_DIR="$TMP/custom-home" run_setup "$MEMORY_DIR" true || { cat "$TMP/setup.log"; exit 1; }
assert "setup deploys skills to CLAUDE_CONFIG_DIR" test -f "$TMP/custom-home/skills/review-gate/SKILL.md"
assert "setup registers the kata startup hook in a fresh custom Claude home" \
  jq -e '[.hooks.SessionStart[].hooks[].command] == ["bash ~/.agent-shared/hooks/kata-entry.sh claude 1", "bash ~/.agent-shared/hooks/kata-entry.sh claude 2"]' "$TMP/custom-home/settings.json"
mkdir -p "$TMP/custom-home2/skills" "$TMP/custom-herdr-app2"
printf 'custom profile herdr\n' >"$TMP/custom-herdr-app2/SKILL.md"
ln -s "$TMP/custom-herdr-app2" "$TMP/custom-home2/skills/herdr-app"
cat >"$TMP/custom-claude-settings.json" <<'JSON'
{
  "model": "sonnet",
  "enabledPlugins": {"kata@kata-local": true, "other@local": true},
  "hooks": {"SessionStart": [
    {"hooks": [
      {"type": "command", "command": "echo local"},
      {"type": "command", "command": "bash ~/.agent-shared/hooks/kata-entry.sh claude 1"},
      {"type": "command", "command": "bash ~/.agent-shared/hooks/kata-entry.sh claude 2"}
    ]}
  ]}
}
JSON
ln -s "$TMP/custom-claude-settings.json" "$TMP/custom-home2/settings.json" || exit 1
mkdir -p "$TMP/other-codex"
cat >"$TMP/custom-codex-config.toml" <<'TOML'
model = "local"
# Keep this comment.
developer_instructions = '''
[plugins."kata@kata-codex"]
enabled = true
'''

[plugins."kata@kata-codex"]
enabled = true

[plugins."other@local"]
enabled = true
TOML
ln -s "$TMP/custom-codex-config.toml" "$TMP/other-codex/config.toml" || exit 1
cat >"$TMP/custom-codex-hooks.json" <<'JSON'
{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo local"}]}]}}
JSON
rm -f "$TMP/other-codex/hooks.json"
ln -s "$TMP/custom-codex-hooks.json" "$TMP/other-codex/hooks.json" || exit 1
CLAUDE_CONFIG_DIR="$TMP/custom-home2" run_setup "$MEMORY_DIR" true || { cat "$TMP/setup.log"; exit 1; }
assert "setup preserves a custom herdr link in a custom claude home" grep -Fxq 'custom profile herdr' "$TMP/custom-home2/skills/herdr-app/SKILL.md"
assert "setup removes only the legacy plugin in a custom Claude home" \
  jq -e '.model == "sonnet" and .enabledPlugins == {"other@local": true}' "$TMP/custom-home2/settings.json"
assert "setup preserves the custom Claude settings link" resolves_to "$TMP/custom-home2/settings.json" "$TMP/custom-claude-settings.json"
assert "setup preserves the custom Codex settings link" resolves_to "$TMP/other-codex/config.toml" "$TMP/custom-codex-config.toml"
assert "setup preserves the custom Codex hooks link" resolves_to "$TMP/other-codex/hooks.json" "$TMP/custom-codex-hooks.json"
assert "setup removes only the legacy plugin in a custom Codex home" \
  diff -u <(cat <<'TOML'
model = "local"
# Keep this comment.
developer_instructions = '''
[plugins."kata@kata-codex"]
enabled = true
'''

[plugins."other@local"]
enabled = true
TOML
  ) "$TMP/other-codex/config.toml"
assert "the custom Claude home keeps both commands required for rollback" \
  jq -e '[.hooks.SessionStart[].hooks[].command] == ["echo local", "bash ~/.agent-shared/hooks/kata-entry.sh claude 1", "bash ~/.agent-shared/hooks/kata-entry.sh claude 2"]' "$TMP/custom-home2/settings.json"
assert "setup registers the kata startup hook alongside custom Codex hooks" \
  jq -e '[.hooks.SessionStart[].hooks[].command] == ["echo local", "bash ~/.agent-shared/hooks/kata-entry.sh codex"]' "$TMP/other-codex/hooks.json"
for settings in "$TMP/custom-claude-settings.json" "$TMP/custom-codex-hooks.json"; do
  assert "an independent settings file registers kata on resume" \
    jq -e 'any(.hooks.SessionStart[]; any(.hooks[]; .command | contains("kata-entry.sh")) and (.matcher | split("|") | index("resume") != null))' "$settings"
done
cp "$TMP/custom-claude-settings.json" "$TMP/before-claude-rerun.json" || exit 1
cp "$TMP/custom-codex-hooks.json" "$TMP/before-codex-rerun.json" || exit 1
cat >"$TMP/custom-codex-config.toml" <<'TOML'
[plugins]
"other@local".enabled = true
"kata@kata-codex" = { enabled = true }
TOML
CLAUDE_CONFIG_DIR="$TMP/custom-home2" run_setup "$MEMORY_DIR" true || { cat "$TMP/setup.log"; exit 1; }
assert "setup removes the legacy plugin in inline tables without changing other plugins" \
  diff -u - "$TMP/custom-codex-config.toml" <<'TOML'
[plugins]
"other@local".enabled = true
TOML
assert "a rerun preserves the custom Claude hook group" cmp "$TMP/custom-claude-settings.json" "$TMP/before-claude-rerun.json"
assert "a rerun keeps exactly one kata startup hook in the custom Codex home" cmp "$TMP/custom-codex-hooks.json" "$TMP/before-codex-rerun.json"

mv "$HOME_DIR/.codex/skills" "$TMP/previous-codex-farm"
mv "$HOME_DIR/.claude/skills" "$TMP/previous-claude-farm"
mv "$DOTFILES/claude/skills" "$TMP/old-claude-sources"
mv "$DOTFILES/codex/skills" "$TMP/old-codex-sources"
cp "$REPO/agent-shared/managed-skills.tsv" "$DOTFILES/agent-shared/managed-skills.tsv"
mkdir -p "$HOME_DIR/.codex/skills/.system"
printf 'builtin\n' >"$HOME_DIR/.codex/skills/.system/marker.txt"
ln -s "$DOTFILES/agent-shared/skills/review-gate" "$HOME_DIR/.codex/skills/review-gate"
ln -s "$DOTFILES/agent-shared/skills/deslop" "$HOME_DIR/.codex/skills/my-deslop"
assert "setup handles a private alias to a managed skill" run_setup
assert "Codex keeps the alias" resolves_to "$HOME_DIR/.codex/skills/my-deslop" "$DOTFILES/agent-shared/skills/deslop"
assert "Claude does not inherit the alias" test ! -e "$HOME_DIR/.claude/skills/my-deslop"
mkdir -p "$DOTFILES/agent-shared/skills/my-deslop" "$DOTFILES/codex/skills"
echo shared >"$DOTFILES/agent-shared/skills/my-deslop/SKILL.md"
ln -s "$DOTFILES/agent-shared/skills/review-gate" "$DOTFILES/codex/skills/my-deslop"
mkdir "$DOTFILES/codex/skills/private-skill"
echo private >"$DOTFILES/codex/skills/private-skill/SKILL.md"
ln -s "$TMP/old-checkout/codex/skills/private-skill" "$HOME_DIR/.codex/skills/private-skill"
assert "setup handles conflicting shared and legacy names" run_setup
assert "Codex recovers a private skill after the checkout moves" grep -qx private "$HOME_DIR/.codex/skills/private-skill/SKILL.md"
assert "Codex still uses the private alias" resolves_to "$HOME_DIR/.codex/skills/my-deslop" "$DOTFILES/agent-shared/skills/deslop"
assert "Claude uses the new shared skill" grep -qx shared "$HOME_DIR/.claude/skills/my-deslop/SKILL.md"
rm "$DOTFILES/codex/skills/my-deslop"
mv "$DOTFILES/codex/skills/private-skill" "$TMP/private-source"
mv "$HOME_DIR/.codex/skills/private-skill" "$TMP/private-copy"
rm "$HOME_DIR/.codex/skills/my-deslop"
assert "setup consolidates per-skill links" run_setup
assert "Codex can read its existing builtins immediately" grep -qx builtin "$HOME_DIR/.codex/skills/.system/marker.txt"
for host in claude codex; do
  assert "$host links the entire shared directory" directly_links_to "$HOME_DIR/.$host/skills" "$DOTFILES/agent-shared/skills"
done
mkdir -p "$DOTFILES/agent-shared/skills/added"
echo added >"$DOTFILES/agent-shared/skills/added/SKILL.md"
for host in claude codex; do
  assert "$host sees newly added skills without setup" grep -qx added "$HOME_DIR/.$host/skills/added/SKILL.md"
done
mv "$DOTFILES/agent-shared/skills/added" "$TMP/removed"
for host in claude codex; do
  assert "$host drops removed skills without setup" test ! -e "$HOME_DIR/.$host/skills/added"
done
mkdir -p "$HOME_DIR/.codex/skills/.system"
echo generated >"$HOME_DIR/.codex/skills/.system/generated"
for host in claude codex; do
  mkdir -p "$DOTFILES/$host/skills"
  cp -R "$DOTFILES/agent-shared/skills/grilling" "$DOTFILES/$host/skills/grilling" || exit 1
done
cp -R "$DOTFILES/agent-shared/skills/deslop" "$DOTFILES/claude/skills/deslop" || exit 1
ln -s "$DOTFILES/claude/skills/deslop" "$DOTFILES/opencode/skills/my-deslop"
cp "$DOTFILES/claude/skills/grilling/SKILL.md" "$TMP/legacy-grilling"
assert "setup keeps the shared directory on rerun" run_setup
assert "OpenCode keeps its managed alias" test -f "$CONFIG_DIR/opencode/skills/my-deslop/SKILL.md"
for host in claude codex; do
  assert "$host retires the legacy managed copy" test ! -e "$DOTFILES/$host/skills/grilling"
  assert "$host keeps the original skill" cmp "$TMP/legacy-grilling" "$HOME_DIR/.$host/skills.back.d/legacy-grilling/SKILL.md"
  assert "$host still reads the shared skill" test "$HOME_DIR/.$host/skills/grilling/SKILL.md" -ef "$DOTFILES/agent-shared/skills/grilling/SKILL.md"
done
if sed -n '/^# BEGIN managed external skills$/,/^# END managed external skills$/p' "$DOTFILES/.gitignore" | grep -Eq '^/(claude|codex)/skills/grilling$'; then
  ng "sync drops retired paths from the generated ignore rules"
else
  ok "sync drops retired paths from the generated ignore rules"
fi
assert "Codex keeps its own generated files" grep -qx generated "$DOTFILES/agent-shared/skills/.system/generated"
assert "rerun creates no additional backup" test ! -e "$HOME_DIR/.codex/skills.back.2"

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
mv "$HOME_DIR/.agent-shared" "$TMP/previous-shared"
ln -s "$DOTFILES/agent-shared" "$HOME_DIR/.agent-shared"
mkdir -p "$DOTFILES/agent-shared/skills/shared-update"
echo first >"$DOTFILES/agent-shared/skills/shared-update/SKILL.md"
mv "$HOME_DIR/.codex" "$TMP/installed-codex"
ln -s "$DOTFILES/codex" "$HOME_DIR/.codex"
echo runtime >"$DOTFILES/codex/history.jsonl"
touch "$DOTFILES/codex/.sqlite-maintenance.lock"
mkdir "$DOTFILES/codex/thread-writer-locks" "$DOTFILES/codex/tmp"
touch "$DOTFILES/codex/tmp/old-run"
assert "setup succeeds after migrating the old homes" run_setup
assert "rerun leaves the Claude home backup alone" test ! -e "$HOME_DIR/.claude.back.1"
echo second >"$DOTFILES/agent-shared/skills/shared-update/SKILL.md"
assert "Codex follows shared skill updates after migrating a linked shared home" grep -qx second "$HOME_DIR/.codex/skills/shared-update/SKILL.md"
assert "Codex home becomes a real directory" test ! -L "$HOME_DIR/.codex"
assert "Codex runtime remains available after migrating an old checkout link" grep -qx runtime "$HOME_DIR/.codex/history.jsonl"
assert "Codex maintenance lock stays in the old home" test ! -e "$HOME_DIR/.codex/.sqlite-maintenance.lock"
assert "Codex thread writer locks stay in the old home" test ! -e "$HOME_DIR/.codex/thread-writer-locks"
assert "Codex temporary files stay in the old home" test ! -e "$HOME_DIR/.codex/tmp/old-run"
assert "Codex uses the checkout config after migrating the old link" resolves_to "$HOME_DIR/.codex/config.toml" "$DOTFILES/codex/config.toml"
if [ -n "$persist_home" ]; then
  app_home="$TMP/previous-herdr-home"
  echo previous >"$app_home"
  local_app_data="$TMP/previous-localappdata"
  mkdir "$local_app_data" || exit 1
  echo previous >"$local_app_data/noctty" || exit 1
  assert "normal Windows setup handles files at the Noctty and Herdr homes" run_setup "$MEMORY_DIR" false
  assert "Noctty's previous home is backed up" grep -qx previous "$local_app_data/noctty.back"
  assert "Noctty can read the Windows configuration" resolves_to "$local_app_data/noctty/config.ghostty" "$DOTFILES/ghostty/config.windows.ghostty"
  local_app_data="$TMP/localappdata"
  assert "Herdr's previous home is backed up" grep -qx previous "$app_home.back"
  assert "Herdr can read the Windows keymap" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
  assert "Herdr can read the Windows settings" resolves_to "$app_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
fi

if [ -n "$persist_home" ]; then
  app_home="$TMP/scoop/apps/herdr-app/current/data"
  mv "$app_home" "$TMP/separate-app"
  ln -s "$persist_home" "$app_home"
  assert "setup accepts Scoop's data link" run_setup
  assert "Scoop still manages the data link" resolves_to "$app_home" "$persist_home"
  assert "Scoop keeps the settings" resolves_to "$app_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
  unlink "$app_home"
  mv "$persist_home" "$TMP/separate-persist"
else
  app_home="$TMP/linked-herdr"
fi
mkdir -p "$TMP/outside/app" "$TMP/outside/core" "$TMP/outside/plugins"
echo local >"$TMP/outside/app/settings.json"
echo state >"$TMP/outside/app/layout"
ln -s "$TMP/outside/app" "$app_home"
mv "${HERDR_CORE_CONFIG%/*}" "$TMP/previous-core"
ln -s "$TMP/outside/core" "${HERDR_CORE_CONFIG%/*}"
mv "$agy_config/plugins" "$TMP/previous-plugins"
ln -s "$TMP/outside/plugins" "$agy_config/plugins"
mv "$HOME_DIR/.agents" "$TMP/previous-agents"
mkdir -p "$TMP/outside/profile" "$TMP/outside/personal-skills/private"
echo private >"$TMP/outside/personal-skills/private/SKILL.md"
ln -s "$TMP/outside/personal-skills" "$TMP/outside/profile/skills"
ln -s "$TMP/outside/profile" "$HOME_DIR/.agents"
if [ -n "$persist_home" ]; then
  ln -s "$TMP/outside/app" "$persist_home"
  mkdir -p "$TMP/outside/mods" "$TMP/outside/launcher"
  ln -s "$TMP/outside/mods" "$TMP/outside/app/mods"
  ln -s "$TMP/outside/launcher" "$TMP/outside/mods/launch-codex"
fi
outside_snapshot() {
  python3 - "$TMP/outside" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
for item in sorted(root.rglob("*")):
    if item.is_symlink():
        value = ("link", str(item.readlink()))
    elif item.is_dir():
        value = ("directory",)
    else:
        value = ("file", item.read_bytes())
    print(ascii((str(item.relative_to(root)), value)))
PY
}
outside_snapshot >"$TMP/before" || exit 1
assert "setup repairs misdirected parents" run_setup
assert "Herdr retains the previous link" resolves_to "$app_home.back" "$TMP/outside/app"
assert "Herdr retains its layout" grep -qx state "$app_home/layout"
assert "Herdr uses the OS settings after repair" resolves_to "$app_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
assert "Herdr uses the OS keymap after repair" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
assert "OpenCode retains private skills" grep -qx private "$HOME_DIR/.agents/skills/private/SKILL.md"
assert "OpenCode receives shared skills" resolves_to "$HOME_DIR/.agents/skills/review-gate" "$DOTFILES/agent-shared/skills/review-gate"
assert "Core uses the OS config after repair" resolves_to "$HERDR_CORE_CONFIG" "$HERDR_CORE_SOURCE"
assert "Antigravity has reviewers after repair" resolves_to "$agy_config/plugins/dotfiles-reviewers" "$DOTFILES/antigravity/plugins/dotfiles-reviewers"
if [ -n "$persist_home" ]; then
  assert "Scoop repairs both links to the same unrelated folder" resolves_to "$persist_home/settings.json" "$HERDR_APP_SETTINGS_SOURCE"
  assert "Herdr installs launchers locally" resolves_to "$app_home/mods/launch-codex/main.js" "$DOTFILES/herdr-app/mods/launch-agent.js"
fi
assert "setup can repeat the repair" run_setup
assert "no new parent backup" test ! -L "$app_home.back.1"
outside_snapshot >"$TMP/after" || exit 1
assert "outside directories are untouched" diff "$TMP/before" "$TMP/after"

mkdir "$TMP/ancestor"
app_home="$TMP/ancestor/herdr-without-defaults"
ln -s "$TMP/ancestor" "$app_home"
rm "$HERDR_APP_SETTINGS_SOURCE" || exit 1
assert "setup works without settings for this OS" run_setup
assert "Herdr App skips other systems' settings" test ! -e "$app_home/settings.json"
assert "Herdr App still installs the keymap" resolves_to "$app_home/keys.json" "$HERDR_APP_KEYS_SOURCE"
assert "Herdr no longer points at its parent" test ! -L "$app_home"
app_home="$TMP/herdr-with-local-settings"
ln -s "$TMP/outside/app" "$app_home"
assert "setup migrates a linked home without OS defaults" run_setup
assert "Herdr keeps existing settings without OS defaults" grep -qx local "$app_home/settings.json"

mv "$state/personal.active" "$TMP/pre-switch-marker"
assert "incomplete SQLite setup fails without reverting to Git" reject_setup
mv "$TMP/pre-switch-marker" "$state/personal.active"
assert "setup can repeat after SQLite adoption" run_setup
assert "setup does not reconnect SQLite users to Git" test ! -L "$HOME_DIR/.codex/memory"

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
