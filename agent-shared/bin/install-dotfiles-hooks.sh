#!/usr/bin/env bash
set -eu

repo_root=$(git rev-parse --show-toplevel)
cd "$repo_root"
hook_dir=$(git rev-parse --git-path hooks)
case "$hook_dir" in /* | ?:/*) ;; *) hook_dir="$repo_root/$hook_dir" ;; esac
mkdir -p "$hook_dir"
git config --local dotfiles.portabilityCheck true

install_pre_commit() (
  name=pre-commit
  source="$repo_root/agent-shared/git-hooks/pre-commit"
  marker='# managed by dotfiles: portability dispatcher'
  hook="$hook_dir/$name"
  runner="$hook.dotfiles"

  if [ -f "$hook" ] && grep -Fxq "$marker" "$hook"; then
    cp "$source" "$runner"
    chmod +x "$runner"
    exit 0
  fi
  if [ -e "$runner" ] || [ -L "$runner" ]; then
    echo "dotfiles hooks: $runner already exists and is not managed by this installer" >&2
    exit 1
  fi

  previous=
  if [ -e "$hook" ] || [ -L "$hook" ]; then
    previous=$(mktemp "$hook_dir/$name.previous.XXXXXX")
  fi
  dispatcher=$(mktemp "$hook_dir/$name.install.XXXXXX")
  trap 'rm -f "$dispatcher"; if [ -n "$previous" ] && [ ! -e "$hook" ]; then mv "$previous" "$hook"; fi' EXIT
  {
    printf '#!/bin/sh\n%s\nset -eu\n' "$marker"
    printf 'hook_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)\n'
    printf '"$hook_dir/%s.dotfiles" "$@"\n' "$name"
    if [ -n "$previous" ]; then
      printf 'if [ -x "$hook_dir/%s" ]; then exec "$hook_dir/%s" "$@"; fi\n' "${previous##*/}" "${previous##*/}"
    fi
  } > "$dispatcher"
  chmod +x "$dispatcher"
  cp "$source" "$runner"
  chmod +x "$runner"
  if [ -n "$previous" ]; then
    mv "$hook" "$previous"
  fi
  mv "$dispatcher" "$hook"
  trap - EXIT
)

install_pre_commit

# 以前の版が入れた skill の出典表の生成器と、その post-checkout・post-merge の登録を外す。
# 登録を外せなかったら、登録が呼ぶ生成器を残して止める。
unset_retired() {
  rc=0
  git config --local --unset-all "$1" || rc=$?
  # 5 はキーが無いとき
  [ "$rc" = 0 ] || [ "$rc" = 5 ] || { echo "dotfiles hooks: could not remove $1 from the Git config" >&2; exit 1; }
}
unset_retired hook.dotfiles-skill-sources.event
unset_retired hook.dotfiles-skill-sources.command
# 旧 Git 向けに置いた hook は、この repo 専用の hooks ディレクトリにあり、置いたときのまま変わっていないものだけ消す。
retired_hook='#!/bin/sh
# managed by dotfiles: skill sources
if git hook list "$(basename "$0")" 2>/dev/null | grep -Fxq dotfiles-skill-sources; then exit 0; fi
runner="$(git rev-parse --git-common-dir)/dotfiles-hooks/refresh-skill-sources"
[ ! -x "$runner" ] || exec "$runner" "$@"'
own_hooks="$(cd "$(git rev-parse --git-common-dir)" && pwd -P)/hooks"
if [ "$(cd "$hook_dir" && pwd -P)" = "$own_hooks" ]; then
  for name in post-checkout post-merge; do
    hook="$hook_dir/$name"
    if [ -f "$hook" ] && [ "$(cat "$hook")" = "$retired_hook" ]; then
      rm -f "$hook"
    fi
  done
fi
runtime="$(git rev-parse --git-common-dir)/dotfiles-hooks"
if [ -d "$runtime" ] && [ ! -L "$runtime" ]; then
  rm -f "$runtime/refresh-skill-sources" "$runtime/skill-sources.py"
  rmdir "$runtime" 2>/dev/null || :
fi
rm -f "$(git rev-parse --git-path skill-sources.tsv)"
