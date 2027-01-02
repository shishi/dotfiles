#!/usr/bin/env bash
set -eu

root=$(cd "$(dirname "$0")/.." && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
upstream="$tmp/upstream"
checkout="$tmp/checkout with spaces"
hooks="$tmp/shared hooks"
mkdir -p "$upstream" "$hooks"

git -C "$upstream" init -q -b main
git -C "$upstream" config user.name Test
git -C "$upstream" config user.email test@example.invalid
git -C "$upstream" -c commit.gpgSign=false commit --allow-empty -qm old
git -C "$upstream" branch old
cd "$upstream"
mkdir -p agent-shared/bin agent-shared/git-hooks agent-shared/skills/sample
cp "$root/agent-shared/bin/"{check-dotfiles-portability.py,install-dotfiles-hooks.sh,skill-sources.py} agent-shared/bin/
cp "$root/agent-shared/git-hooks/"* agent-shared/git-hooks/
mkdir -p tests standalone/skills
cp "$root/tests/skill-lint.py" tests/
printf '%s\n' '---' 'name: sample' 'description: Sample' '---' > agent-shared/skills/sample/SKILL.md
printf './\tIndependent\thttps://example.org/standalone\n' > standalone/skills/independent.skill-source
source_file=agent-shared/skills/sample.skill-source
printf './\tOriginal\thttps://example.org/one\n' > "$source_file"
git add .
git -c commit.gpgSign=false commit -qm original
git clone -q "$upstream" "$checkout"

printf './\tUpdated\thttps://example.org/two\n' > "$source_file"
printf 'from pathlib import Path\nPath("worktree-generator-ran").touch()\n' > agent-shared/bin/skill-sources.py
printf '#!/usr/bin/env bash\ntouch worktree-runner-ran\n' > agent-shared/git-hooks/refresh-skill-sources
git add .
git -c commit.gpgSign=false commit -qm updated

write_existing_hooks() {
  local directory=$1 name
  mkdir -p "$directory"
  for name in post-checkout post-merge; do
    cat > "$directory/$name" <<'SH'
#!/usr/bin/env bash
set -eu
name=$(basename "$0")
test -f "$(dirname "$0")/$name.support"
echo "$name $*" >> previous-hook-calls
SH
    touch "$directory/$name.support"
    chmod +x "$directory/$name"
  done
}

cd "$checkout"
git config core.hooksPath "$hooks"
native=false
if git -c hook.probe.command=true -c hook.probe.event=post-checkout hook list post-checkout >/dev/null 2>&1; then
  native=true
  write_existing_hooks "$hooks"
fi
installer=agent-shared/bin/install-dotfiles-hooks.sh
bash "$installer"
cache=.git/skill-sources.tsv
grep -Fq $'sample/\tOriginal\thttps://example.org/one\tshared' "$cache"
bash "$installer"
before=$(git rev-parse HEAD)
git pull -q --ff-only
after=$(git rev-parse HEAD)
grep -Fq $'sample/\tUpdated\thttps://example.org/two\tshared' "$cache"
if "$native"; then test "$(cat previous-hook-calls)" = 'post-merge 0'; fi

git checkout -q --detach "$before"
grep -Fq $'sample/\tOriginal\thttps://example.org/one\tshared' "$cache"
if "$native"; then test "$(tail -n 1 previous-hook-calls)" = "post-checkout $after $before 1"; fi
git checkout -q old
test ! -e "$cache"
git checkout -q main
grep -Fq $'sample/\tUpdated\thttps://example.org/two\tshared' "$cache"
test ! -e worktree-generator-ran
test ! -e worktree-runner-ran
if "$native"; then test "$(wc -l < previous-hook-calls)" -eq 4; fi

linked="$tmp/linked checkout"
git worktree add -q --detach "$linked" "$after"
linked_cache=$(git -C "$linked" rev-parse --git-path skill-sources.tsv)
grep -Fq $'sample/\tUpdated\thttps://example.org/two\tshared' "$linked_cache"
git -C "$linked" checkout -q "$before"
grep -Fq $'sample/\tOriginal\thttps://example.org/one\tshared' "$linked_cache"
grep -Fq $'sample/\tUpdated\thttps://example.org/two\tshared' "$cache"
test ! -e "$linked/worktree-generator-ran"
test ! -e "$linked/worktree-runner-ran"

cd "$upstream"
git config core.hooksPath "$hooks"
git checkout -q --detach "$before"
git merge -q --ff-only main
test ! -e "$cache"
test ! -e worktree-generator-ran
test ! -e worktree-runner-ran
if "$native"; then test "$(wc -l < previous-hook-calls)" -eq 2; fi

legacy="$tmp/legacy"
git clone -q "$upstream" "$legacy"
cd "$legacy"
git checkout -q "$before"
git config core.hooksPath "$tmp/legacy hooks"
write_existing_hooks "$tmp/legacy hooks"
export ORIGINAL_GIT
ORIGINAL_GIT=$(command -v git)
mkdir "$tmp/legacy-bin"
cat > "$tmp/legacy-bin/git" <<'SH'
#!/usr/bin/env bash
previous=
for arg do
  if [ "$previous" = hook ] && [ "$arg" = list ]; then exit 129; fi
  previous=$arg
done
exec "$ORIGINAL_GIT" "$@"
SH
chmod +x "$tmp/legacy-bin/git"
export PATH="$tmp/legacy-bin:$PATH"
bash "$installer" 2>"$tmp/legacy-install.log"
for name in post-checkout post-merge; do
  grep -Fq "keeping existing $name" "$tmp/legacy-install.log"
done
git checkout -q "$after"
test "$(cat previous-hook-calls)" = "post-checkout $before $after 1"
git checkout -q "$before"
git config core.hooksPath "$tmp/empty legacy hooks"
bash "$installer"
bash "$installer"
git checkout -q "$after"
grep -Fq $'sample/\tUpdated\thttps://example.org/two\tshared' "$cache"
test ! -e worktree-generator-ran
test ! -e worktree-runner-ran
git checkout -q --detach "$before"
skill=standalone/skills/independent/SKILL.md
mkdir -p "${skill%/*}"
echo '# Invalid' > "$skill"
git add "$skill"
if bash "$tmp/empty legacy hooks/pre-commit" > "$tmp/lint.log" 2>&1; then
  echo 'pre-commit accepted a standalone skill without frontmatter' >&2
  exit 1
fi
grep -Fq "$skill: frontmatter is missing" "$tmp/lint.log"
printf '%s\n' '---' 'name: independent' 'description: Independent' '---' > "$skill"
git add "$skill"
bash "$tmp/empty legacy hooks/pre-commit"
grep -Fq $'independent/\tIndependent\thttps://example.org/standalone\tshared' "$cache"
echo 'ok: setup, checkout, pull, linked worktrees, installed generator, existing and shared hooks'
