#!/usr/bin/env bash
set -eu

repo_root=$(git rev-parse --show-toplevel)
cd "$repo_root"
hook_dir=$(git rev-parse --git-path hooks)
case "$hook_dir" in /* | ?:/*) ;; *) hook_dir="$repo_root/$hook_dir" ;; esac
mkdir -p "$hook_dir"
git config --local dotfiles.portabilityCheck true

migrate_dispatcher() (
  hook="$hook_dir/$1"
  [ -f "$hook" ] && [ ! -L "$hook" ] || exit 0
  {
    IFS= read -r shebang && [ "$shebang" = '#!/bin/sh' ] || exit 0
    IFS= read -r marker && [ "$marker" = "# managed by dotfiles: $2" ] || exit 0
  } < "$hook"
  dispatcher=$(mktemp "$hook.install.XXXXXX")
  trap 'rm -f "$dispatcher"' EXIT
  cp -p "$hook" "$dispatcher"
  sed '1s|^#!/bin/sh$|#!/usr/bin/env bash|' "$hook" > "$dispatcher"
  mv -f "$dispatcher" "$hook"
)

# $1 の hook を、既存の hook を残したまま、この repo の検査を先に呼ぶ入口に置き換える。
install_hook() (
  name=$1
  source="$repo_root/agent-shared/git-hooks/$name"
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
    printf '#!/usr/bin/env bash\n%s\nset -eu\n' "$marker"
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

install_hook pre-commit
migrate_dispatcher pre-commit 'portability dispatcher'

# 以前の版がこの repo に入れた commit-msg の入口を外す。件名の検査は個人の git 設定の hook
# (hook.agent-commit-msg) がどの repo でも行う。入口が保存していた元の hook があれば元の名前に戻す。
# 設定の hook に対応しない Git (2.53 以前) では、後継が動かないので入口を残す。
retire_hook() (
  hook="$hook_dir/$1"
  [ -f "$hook" ] && grep -Fxq '# managed by dotfiles: portability dispatcher' "$hook" || exit 0
  git -c hook.dotfiles-probe.command=true -c "hook.dotfiles-probe.event=$1" hook list "$1" 2>/dev/null |
    grep -Fxq dotfiles-probe || exit 0
  previous=$(sed -n 's/^if \[ -x "$hook_dir\/\([^"]*\)" \].*/\1/p' "$hook" | head -n 1)
  if [ -n "$previous" ] && { [ -e "$hook_dir/$previous" ] || [ -L "$hook_dir/$previous" ]; }; then
    mv -f "$hook_dir/$previous" "$hook"
  else
    rm -f "$hook"
  fi
  rm -f "$hook.dotfiles"
)
retire_hook commit-msg
migrate_dispatcher commit-msg 'portability dispatcher'
for name in post-checkout post-merge; do
  migrate_dispatcher "$name" 'skill sources'
done

runtime="$(git rev-parse --git-common-dir)/dotfiles-hooks"
if [ -L "$runtime" ]; then
  echo "dotfiles hooks: refusing to install through symlink $runtime" >&2
  exit 1
fi
mkdir -p "$runtime"
staging=$(mktemp -d "$runtime/install.XXXXXX")
trap 'rm -rf "$staging"' EXIT
cp "$repo_root/agent-shared/bin/skill-sources.py" "$staging/skill-sources.py"
cp "$repo_root/agent-shared/git-hooks/refresh-skill-sources" "$staging/refresh-skill-sources"
chmod +x "$staging/refresh-skill-sources"
for file in skill-sources.py refresh-skill-sources; do
  if [ -d "$runtime/$file" ]; then
    echo "dotfiles hooks: expected a file at $runtime/$file" >&2
    exit 1
  fi
  mv -f "$staging/$file" "$runtime/$file"
done

hook_name=dotfiles-skill-sources
hook_command='exec "$(git rev-parse --git-common-dir)/dotfiles-hooks/refresh-skill-sources"'
if git -c "hook.$hook_name.command=$hook_command" -c "hook.$hook_name.event=post-checkout" \
    hook list post-checkout >/dev/null 2>&1; then
  git config --local "hook.$hook_name.command" "$hook_command"
  for name in post-checkout post-merge; do
    if ! git config --local --get-all "hook.$hook_name.event" | grep -Fxq "$name"; then
      git config --local --add "hook.$hook_name.event" "$name"
    fi
  done
else
  for name in post-checkout post-merge; do
    hook="$hook_dir/$name"
    if [ -e "$hook" ] || [ -L "$hook" ]; then
      if [ ! -f "$hook" ] || ! grep -Fxq '# managed by dotfiles: skill sources' "$hook"; then
        echo "dotfiles hooks: keeping existing $name; this Git cannot add the skill sources hook" >&2
      fi
      continue
    fi
    (set -C; cat > "$hook") <<'SH'
#!/usr/bin/env bash
# managed by dotfiles: skill sources
if git hook list "$(basename "$0")" 2>/dev/null | grep -Fxq dotfiles-skill-sources; then exit 0; fi
runner="$(git rev-parse --git-common-dir)/dotfiles-hooks/refresh-skill-sources"
[ ! -x "$runner" ] || exec "$runner" "$@"
SH
    chmod +x "$hook"
  done
fi
"$runtime/refresh-skill-sources"
