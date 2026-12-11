#!/bin/bash

link_config_dir() {
  local source_path="$1" target_path="$2" backup n

  if [ -L "$target_path" ] && [ "$source_path" -ef "$target_path" ]; then return 0; fi
  if [ -e "$target_path" ] || [ -L "$target_path" ]; then
    backup="$target_path.back"
    n=1
    while [ -e "$backup" ] || [ -L "$backup" ]; do
      backup="$target_path.back.$n"
      n=$((n + 1))
    done
    mv "$target_path" "$backup" || {
      echo "setup.sh: could not move $target_path; skip"
      return 1
    }
    echo "setup.sh: moved $target_path to $backup"
  fi
  mkdir -p "$(dirname "$target_path")" || return 1
  mkdir -p "$(dirname "$target_path")" || return 1
  ln -sfn "$source_path" "$target_path" || {
    echo "setup.sh: could not link $target_path"
    return 1
  }
}

# Preserve existing agent settings and history before installing a link.
link_agent_path() {
  local source_path="$1" target_path="$2" source_type="${3:--d}" backup_base="${4:-$2.back}" backup n

  if ! test "$source_type" "$source_path"; then
    echo "setup.sh: missing $source_path; skip"
    return 1
  fi
  if [ -L "$target_path" ] && [ "$source_path" -ef "$target_path" ]; then return 0; fi
  if [ -e "$target_path" ] || [ -L "$target_path" ]; then
    backup="$backup_base"
    n=1
    while [ -e "$backup" ] || [ -L "$backup" ]; do
      backup="${backup_base}.${n}"
      n=$((n + 1))
    done
    mv "$target_path" "$backup" || {
      echo "setup.sh: could not move $target_path; skip"
      return 1
    }
    echo "setup.sh: moved $target_path to $backup"
  fi
  mkdir -p "$(dirname "$target_path")" || return 1
  ln -sfn "$source_path" "$target_path" || {
    echo "setup.sh: could not link $target_path"
    return 1
  }
}

configure_codex_config_filter() {
  if ! git -C "$DOTDIR" rev-parse --git-dir >/dev/null 2>&1; then
    echo "setup.sh: $DOTDIR is not a Git checkout; skip Codex config filter"
    return
  fi

  git -C "$DOTDIR" config --local filter.codex-config.clean \
    "bash agent-shared/bin/clean-codex-config.sh" &&
    # smudge のスクリプトが無い古い commit を checkout しても止まらないよう、無ければそのまま出す。
    git -C "$DOTDIR" config --local filter.codex-config.smudge \
      "[ -f agent-shared/bin/smudge-codex-config.sh ] && exec bash agent-shared/bin/smudge-codex-config.sh || exec cat" &&
    git -C "$DOTDIR" config --local filter.codex-config.required true ||
    echo "setup.sh: could not configure Codex config filter"
}


configure_claude_settings_filter() {
  if ! git -C "$DOTDIR" rev-parse --git-dir >/dev/null 2>&1; then
    echo "setup.sh: $DOTDIR is not a Git checkout; skip Claude settings filter"
    return
  fi

  git -C "$DOTDIR" config --local filter.claude-settings.clean     "python3 agent-shared/bin/clean-claude-settings.py" &&
    # smudge のスクリプトが無い古い commit を checkout しても止まらないよう、無ければそのまま出す。
    git -C "$DOTDIR" config --local filter.claude-settings.smudge       "[ -f agent-shared/bin/smudge-claude-settings.py ] && exec python3 agent-shared/bin/smudge-claude-settings.py || exec cat" &&
    git -C "$DOTDIR" config --local filter.claude-settings.required true ||
    echo "setup.sh: could not configure Claude settings filter"
}

configure_antigravity_settings_filter() {
  git -C "$DOTDIR" config --local filter.antigravity-settings.clean \
    "bash agent-shared/bin/clean-antigravity-settings.sh" &&
    git -C "$DOTDIR" config --local filter.antigravity-settings.smudge \
      "bash agent-shared/bin/smudge-antigravity-settings.sh" &&
    git -C "$DOTDIR" config --local filter.antigravity-settings.required true
}

approved_memory_url() {
  local url=${1%/}
  case "${url%.git}" in
    https://github.com/shishi/agent-memory|ssh://git@github.com/shishi/agent-memory|git@github.com:shishi/agent-memory) return 0 ;;
    *) return 1 ;;
  esac
}

approved_memory_repo() {
  local origin push_urls url
  [ -e "$1/.git" ] && git -C "$1" rev-parse --verify HEAD >/dev/null 2>&1 || return 1
  origin=$(git -C "$1" remote get-url origin) && approved_memory_url "$origin" || return 1
  push_urls=$(git -C "$1" remote get-url --push --all origin) || return 1
  while IFS= read -r url; do
    approved_memory_url "$url" || return 1
  done <<< "$push_urls"
}

# Environment
case "$(uname -s)" in
MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;;
esac

if [ -d /.jbdevcontainer ]; then
  XDG_CONFIG_HOME=/.jbdevcontainer/config
elif [ -z "${XDG_CONFIG_HOME:-}" ]; then
  XDG_CONFIG_HOME="$HOME/.config"
fi
mkdir -p "$XDG_CONFIG_HOME"

DOTDIR="$(cd "$(dirname "$0")" && pwd -P)"
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o StrictHostKeyChecking=accept-new}"

# Shells
link_config_dir "$DOTDIR/fish" "$XDG_CONFIG_HOME/fish"

# OpenCode (設定ファイルと kata の入口だけをリンクし、端末ローカルな状態は実ディレクトリに残す)
mkdir -p "$XDG_CONFIG_HOME/opencode"
link_agent_path "$DOTDIR/opencode/opencode.json" "$XDG_CONFIG_HOME/opencode/opencode.json" -f || exit 1
link_agent_path "$DOTDIR/opencode/skills" "$XDG_CONFIG_HOME/opencode/skills" -d || exit 1
link_agent_path "$DOTDIR/opencode/agent" "$XDG_CONFIG_HOME/opencode/agent" -d || exit 1
link_agent_path "$DOTDIR/opencode/kata" "$XDG_CONFIG_HOME/opencode/kata" -d || exit 1
link_agent_path "$DOTDIR/opencode/AGENTS.md" "$XDG_CONFIG_HOME/opencode/AGENTS.md" -f || exit 1
link_agent_path "$DOTDIR/opencode/commands" "$XDG_CONFIG_HOME/opencode/commands" -d || exit 1
link_agent_path "$DOTDIR/opencode/plugin" "$XDG_CONFIG_HOME/opencode/plugin" -d || exit 1
link_agent_path "$DOTDIR/opencode/themes" "$XDG_CONFIG_HOME/opencode/themes" -d || exit 1

if [ -L "$XDG_CONFIG_HOME/nushell" ]; then
  rm "$XDG_CONFIG_HOME/nushell"
fi
mkdir -p "$XDG_CONFIG_HOME/nushell"
link_agent_path "$DOTDIR/nushell/config.nu" "$XDG_CONFIG_HOME/nushell/config.nu" -f || exit 1
link_agent_path "$DOTDIR/nushell/env.nu" "$XDG_CONFIG_HOME/nushell/env.nu" -f || exit 1

# Editors
for dir in nvim helix; do
  link_config_dir "$DOTDIR/$dir" "$XDG_CONFIG_HOME/$dir"
done

for file in .vimrc .gvimrc; do
  link_agent_path "$DOTDIR/$file" "$HOME/$file" -f || exit 1
done

if [ "${REMOTE_CONTAINERS:-}" != true ]; then
  emacs_dir="$(dirname "$DOTDIR")/emacs"
  if ! git -C "$emacs_dir" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$(dirname "$DOTDIR")" clone git@github.com:shishi/emacs.git ||
      echo "setup.sh: could not clone emacs; rerun setup.sh"
  fi
  if git -C "$emacs_dir" rev-parse --verify HEAD >/dev/null 2>&1; then
    link_config_dir "$emacs_dir" "$HOME/.emacs.d"
  fi
fi

# Terminals
if [ "${REMOTE_CONTAINERS:-}" != true ]; then
  link_config_dir "$DOTDIR/wezterm" "$XDG_CONFIG_HOME/wezterm"
  case "$(uname -s)" in
  Darwin | Linux) link_config_dir "$DOTDIR/ghostty" "$XDG_CONFIG_HOME/ghostty" ;;
  MINGW* | MSYS*)
    noctty_config_dir="$(cygpath -u "$LOCALAPPDATA")/noctty"
    [ ! -L "$noctty_config_dir" ] || rm "$noctty_config_dir"
    mkdir -p "$noctty_config_dir"
    link_agent_path "$DOTDIR/ghostty/config.windows.ghostty" "$noctty_config_dir/config.ghostty" -f || exit 1
    link_agent_path "$DOTDIR/ghostty/config.shared.ghostty" "$noctty_config_dir/config.shared.ghostty" -f || exit 1
    ;;
  esac
fi

# herdr-core reads %APPDATA% on Windows and $XDG_CONFIG_HOME elsewhere.
case "$(uname -s)" in
MINGW* | MSYS*)
  herdr_config_root="$(cygpath -u "$APPDATA")"
  herdr_config_os=windows
  ;;
*)
  herdr_config_root="$XDG_CONFIG_HOME"
  herdr_config_os=unix
  ;;
esac
mkdir -p "$herdr_config_root/herdr-core"
link_agent_path "$DOTDIR/herdr-core/config.$herdr_config_os.toml" "$herdr_config_root/herdr-core/config.toml" -f || exit 1

# On Linux the core runs as a transient user unit named hc-serve-<id>; systemd
# applies a drop-in for that name prefix to each of them.
if [ "$(uname -s)" = Linux ] && command -v systemctl >/dev/null 2>&1; then
  herdr_serve_dropin="$XDG_CONFIG_HOME/systemd/user/hc-serve-.service.d"
  mkdir -p "$herdr_serve_dropin"
  link_agent_path "$DOTDIR/herdr-core/hc-serve.herdr-env.conf" "$herdr_serve_dropin/herdr-env.conf" -f || exit 1
  systemctl --user daemon-reload ||
    echo "setup.sh: systemd user manager not reloaded; the Herdr Core drop-in applies after the next login"
fi

# Herdr app keeps its own state in the same folder, so link individual files.
# Each OS starts from the app's own defaults (Cmd-based on macOS); the Ctrl+;
# chords for navigating panes, tabs, spaces and agents are the same on every OS.
# Package managers may move the app home with HERDR_APP_HOME (Scoop does).
case "$(uname -s)" in
Darwin) herdr_app_keys="$DOTDIR/herdr-app/keys.macos.json" ;;
Linux) herdr_app_keys="$DOTDIR/herdr-app/keys.linux.json" ;;
*) herdr_app_keys="$DOTDIR/herdr-app/keys.windows.json" ;;
esac
if [ -n "${HERDR_APP_HOME:-}" ]; then
  case "$(uname -s)" in
  MINGW* | MSYS*) herdr_app_home="$(cygpath -u "$HERDR_APP_HOME")" ;;
  *) herdr_app_home="$HERDR_APP_HOME" ;;
  esac
else
  herdr_app_home="$XDG_CONFIG_HOME/herdr-app"
fi
link_herdr_app_file() {
  local src="$1" dst="$2"
  if [ -f "$src" ] && [ ! -d "$dst" ] &&
    ln -sfn "$src" "$dst" && [ -L "$dst" ] && [ "$src" -ef "$dst" ]; then
    return 0
  fi
  echo "setup.sh: could not link $dst to $src" >&2
  return 1
}

install_herdr_app_files() {
  local dest="$1" mod
  mkdir -p "$dest" || return 1
  if [ "$herdr_config_os" = windows ]; then
    for mod in launch-codex launch-claude launch-agy; do
      mkdir -p "$dest/mods/$mod" || return 1
      link_herdr_app_file "$DOTDIR/herdr-app/mods/launch-agent.js" "$dest/mods/$mod/main.js" || return 1
      link_herdr_app_file "$DOTDIR/herdr-app/mods/$mod/mod.json" "$dest/mods/$mod/mod.json" || return 1
    done
  fi
  link_herdr_app_file "$herdr_app_keys" "$dest/keys.json"
}

install_herdr_app_files "$herdr_app_home" || exit 1
# After an in-app update Scoop's current/data can be a separate directory.
# Scoop reattaches persist/herdr-app/data on its next package update.
if [ "$herdr_config_os" = windows ]; then
  herdr_app_home="${herdr_app_home%/}"
  case "$herdr_app_home" in
  */apps/herdr-app/current/data)
    herdr_persist="${herdr_app_home%/apps/herdr-app/current/data}/persist/herdr-app/data"
    if [ -d "$herdr_persist" ] && [ ! "$herdr_app_home" -ef "$herdr_persist" ]; then
      install_herdr_app_files "$herdr_persist" || exit 1
    fi
    ;;
  esac
fi

# Herdr's terminal takes Ctrl+J before macSKK sees it, so the skk-kana mod
# selects the hiragana mode instead (docs/herdr-app.md). Herdr writes its own
# files into the mod folder, so link the sources one by one.
if [ "$(uname -s)" = Darwin ]; then
  herdr_skk_kana_src="$DOTDIR/herdr-app/mods/skk-kana"
  herdr_skk_kana="$herdr_app_home/mods/skk-kana"
  mkdir -p "$herdr_skk_kana"
  link_agent_path "$herdr_skk_kana_src/main.js" "$herdr_skk_kana/main.js" -f || exit 1
  link_agent_path "$herdr_skk_kana_src/mod.json" "$herdr_skk_kana/mod.json" -f || exit 1
  if [ ! -x "$herdr_skk_kana/select-input-source" ] ||
    [ "$herdr_skk_kana_src/select-input-source.swift" -nt "$herdr_skk_kana/select-input-source" ]; then
    if command -v swiftc >/dev/null 2>&1; then
      swiftc -O -o "$herdr_skk_kana/select-input-source" "$herdr_skk_kana_src/select-input-source.swift" ||
        echo "setup.sh: skk-kana helper build failed"
    else
      echo "setup.sh: swiftc not found, skk-kana helper not built"
    fi
  fi
fi

mkdir -p "$XDG_CONFIG_HOME/hunk"
link_agent_path "$DOTDIR/hunk/config.toml" "$XDG_CONFIG_HOME/hunk/config.toml" -f || exit 1

# Git and package tools
case "$(uname -s)" in
Darwin)
  link_agent_path "$DOTDIR/.gitconfig.mac" "$HOME/.gitconfig" -f || exit 1
  link_agent_path "$DOTDIR/Brewfile" "$HOME/Brewfile" -f || exit 1
  ;;
Linux) link_agent_path "$DOTDIR/.gitconfig.linux" "$HOME/.gitconfig" -f || exit 1 ;;
MINGW* | MSYS*) link_agent_path "$DOTDIR/.gitconfig.win" "$HOME/.gitconfig" -f || exit 1 ;;
esac

link_agent_path "$DOTDIR/.gitignore.global" "$HOME/.gitignore" -f || exit 1

for file in .gemrc .rspec .pryrc .npmrc; do
  link_agent_path "$DOTDIR/$file" "$HOME/$file" -f || exit 1
done

# Agent homes and shared memory
# Claude は設定ファイルと管理対象ディレクトリだけを個別にリンクし、実行時状態は実ディレクトリに残す。
# マウントされた ~/.claude の中にも同じリンクを張れる。
mkdir -p "$HOME/.claude"
link_agent_path "$DOTDIR/claude/CLAUDE.md" "$HOME/.claude/CLAUDE.md" -f || exit 1
link_agent_path "$DOTDIR/claude/settings.json" "$HOME/.claude/settings.json" -f || exit 1
link_agent_path "$DOTDIR/claude/statusline.sh" "$HOME/.claude/statusline.sh" -f || exit 1
link_agent_path "$DOTDIR/claude/keybindings.json" "$HOME/.claude/keybindings.json" -f || exit 1
for dir in agents hooks rules skills commands output-styles; do
  link_agent_path "$DOTDIR/claude/$dir" "$HOME/.claude/$dir" -d || exit 1
done

mkdir -p "$HOME/.agent-shared"
agy_memory=
memory_dir="$(bash "$DOTDIR/agent-shared/bin/resolve-memory-dir.sh")" || memory_dir=
if [ -n "$memory_dir" ]; then
  if [ ! -d "$memory_dir" ]; then
    mkdir -p "$(dirname "$memory_dir")"
    git clone git@github.com:shishi/agent-memory.git "$memory_dir" 2>/dev/null ||
      gh repo clone shishi/agent-memory "$memory_dir" 2>/dev/null ||
      echo "setup.sh: could not clone agent-memory"
  fi
  if approved_memory_repo "$memory_dir"; then
    for target in "$HOME/.claude/memory" "$HOME/.codex/memory" "$HOME/.agent-shared/memory"; do
      if [ -e "$target" ] && [ ! -L "$target" ]; then
        echo "setup.sh: $target is a real path; skip"
      elif [ ! "$target" -ef "$memory_dir" ]; then
        ln -sfn "$memory_dir" "$target"
      fi
    done
    if [ "$HOME/.agent-shared/memory" -ef "$memory_dir" ]; then
      agy_memory=$memory_dir
    fi
  else
    echo "setup.sh: memory repository or its remotes could not be verified; skip memory links and write permission" >&2
  fi
fi

configure_codex_config_filter
configure_claude_settings_filter
if git -C "$DOTDIR" rev-parse --git-dir >/dev/null 2>&1; then
  (cd "$DOTDIR" && bash agent-shared/bin/install-dotfiles-hooks.sh) || {
    echo "setup.sh: dotfiles commit hook installation failed" >&2
    exit 1
  }
fi
mkdir -p "$HOME/.codex"
for file in AGENTS.md config.toml hooks.json teachme-biz.config.toml g-dev.config.toml g-dev-design.config.toml g-dev-gokigen-super-express.config.toml g-dev-qa.config.toml; do
  link_agent_path "$DOTDIR/codex/$file" "$HOME/.codex/$file" -f || exit 1
done
for dir in agents skills; do
  link_agent_path "$DOTDIR/codex/$dir" "$HOME/.codex/$dir" -d || exit 1
done
link_agent_path "$DOTDIR/codex/skills" "$HOME/.agent-shared/skills"
link_agent_path "$DOTDIR/agent-shared/bin" "$HOME/.agent-shared/bin"
link_agent_path "$DOTDIR/agent-shared/hooks" "$HOME/.agent-shared/hooks"

# 旧名 ~/.agents(実ディレクトリ + 個別 link)は互換 symlink に置き換える。
# pull 済みで setup 未実行のセッションが旧 path の hook 参照で壊れないようにする
if [ -d "$HOME/.agents" ] && [ ! -L "$HOME/.agents" ]; then
  rm -f "$HOME/.agents/bin" "$HOME/.agents/hooks" "$HOME/.agents/skills"
  rmdir "$HOME/.agents" 2>/dev/null || echo "setup.sh: ~/.agents is not empty; skip compat link"
fi
[ -e "$HOME/.agents" ] || ln -sfn "$HOME/.agent-shared" "$HOME/.agents"

bash "$DOTDIR/agent-shared/bin/managed-skills.sh" sync ||
  echo "setup.sh: managed skill sync failed"
bash "$DOTDIR/agent-shared/bin/herdr-skills.sh" sync ||
  echo "setup.sh: Herdr skill generation failed"
bash "$DOTDIR/agent-shared/bin/kata-claude-install.sh" ||
  echo "setup.sh: Claude kata plugin install failed"
bash "$DOTDIR/agent-shared/bin/private-mcp-install.sh" ||
  echo "setup.sh: Claude private-mcp plugin install failed"
bash "$DOTDIR/agent-shared/bin/kata-codex-install.sh" ||
  echo "setup.sh: Codex kata plugin install failed"

# エージェントの commit を検査する個人の git 設定の hook (.gitconfig.* の hook.agent-*) は、Git 2.54 以降でしか動かない。
if ! git -c hook.dotfiles-probe.command=true -c hook.dotfiles-probe.event=commit-msg hook list commit-msg 2>/dev/null |
  grep -Fxq dotfiles-probe; then
  echo "setup.sh: this Git does not run hooks defined in the config; agent commits are not checked (needs Git 2.54+)" >&2
fi

agy_config="$HOME/.gemini/config"
mkdir -p "$agy_config/plugins" || exit 1
for py_bin in python3 python; do
  if command -v "$py_bin" >/dev/null 2>&1 && "$py_bin" -c '' >/dev/null 2>&1; then break; fi
  py_bin=
done
if [ -n "$py_bin" ]; then
  if git -C "$DOTDIR" rev-parse --git-dir >/dev/null 2>&1; then
    configure_antigravity_settings_filter || exit 1
  fi
  mkdir -p "$HOME/.gemini/antigravity-cli" || exit 1
  (cd "$DOTDIR" && "$py_bin" agent-shared/bin/antigravity-settings-filter.py install "$agy_memory") || exit 1
  link_agent_path "$DOTDIR/antigravity/settings.json" "$HOME/.gemini/antigravity-cli/settings.json" -f || exit 1
  link_agent_path "$DOTDIR/antigravity/hooks.json" "$agy_config/hooks.json" -f || exit 1
else
  echo "setup.sh: Python unavailable; skip Antigravity settings, hooks and Git filter installation" >&2
fi
link_agent_path "$DOTDIR/codex/AGENTS.md" "$agy_config/AGENTS.md" -f || exit 1
for file in GEMINI.md skills.json; do
  link_agent_path "$DOTDIR/antigravity/$file" "$agy_config/$file" -f || exit 1
done
if [ -L "$agy_config/plugins/pstack" ]; then rm -f "$agy_config/plugins/pstack"; fi
link_agent_path "$DOTDIR/agent-shared/kata/dist/antigravity" "$agy_config/plugins/kata" -d "$agy_config/kata.back" || exit 1

echo "please reload shell"
