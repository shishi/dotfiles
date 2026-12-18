#!/usr/bin/env bash
# Herdr の CLI が出す手引きに repo の上書きを重ねて skill を生成する契約を検証する。
set -u
# Git Bash の ln -s は既定で複製を作るので、setup.sh と同じく Windows の symlink を作らせる。
case "$(uname -s)" in
  MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;;
esac

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
SCRIPT="$REPO/agent-shared/bin/herdr-skills.sh"
PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); echo "ok: $1"; }
ng() { FAIL=$((FAIL + 1)); echo "NG: $1"; }
assert() { local description="$1"; shift; if "$@"; then ok "$description"; else ng "$description"; fi; }

if [ ! -f "$SCRIPT" ]; then
  echo "NG: herdr-skills implementation is missing"
  exit 1
fi

TMP="$(mktemp -d "${TMPDIR:-/tmp}/herdr-skills.XXXXXX")" || exit 1
TMP="$(cd -P "$TMP" && pwd -P)" || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM

DOTFILES="$TMP/dotfiles"
mkdir -p "$DOTFILES/agent-shared/bin" "$DOTFILES/agent-shared/skill-overlays" \
  "$DOTFILES/agent-shared/skills" "$TMP/bin"
cp "$SCRIPT" "$DOTFILES/agent-shared/bin/herdr-skills.sh"

printf -- '---\nname: herdr-core\ndescription: "local core policy"\n---\n\n## Local\n\nlocal core note\n' \
  >"$DOTFILES/agent-shared/skill-overlays/herdr-core.md"
printf -- '---\nname: herdr-app\ndescription: "local app policy"\n---\n' \
  >"$DOTFILES/agent-shared/skill-overlays/herdr-app.md"

# 偽の CLI は、テストが用意したファイルの内容を手引きとして出力する。
cat >"$TMP/bin/hc" <<'EOF'
#!/usr/bin/env bash
[ "$*" = --skill ] || exit 2
[ -f "$FAKE_MANUALS/hc.fail" ] && exit 1
cat "$FAKE_MANUALS/hc.md"
EOF
cat >"$TMP/bin/herdr-app" <<'EOF'
#!/usr/bin/env bash
[ "$*" = --skill ] || exit 2
cat "$FAKE_MANUALS/herdr-app.md"
EOF
chmod +x "$TMP/bin/hc" "$TMP/bin/herdr-app"

MANUALS="$TMP/manuals"
mkdir -p "$MANUALS"
printf '# hc manual\n\nUse hc v1.\n' >"$MANUALS/hc.md"
printf '# herdr-app manual\n\nUse herdr-app v1.\n' >"$MANUALS/herdr-app.md"

run_sync() { # $1=PATH
  HOME="$TMP/home" PATH="$1" FAKE_MANUALS="$MANUALS" bash "$DOTFILES/agent-shared/bin/herdr-skills.sh" sync \
    >"$TMP/sync.log" 2>&1
}

test_failure() { ! run_sync "$1"; }

has_content() { # $1=file, $2=expected content
  [ -f "$1" ] && [ "$(cat "$1"; printf x)" = "$2"x ]
}

core_v1=$'---\nname: herdr-core\ndescription: "local core policy"\n---\n\n## Local\n\nlocal core note\n\n<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/herdr-core.md を編集します。 -->\n\n# hc manual\n\nUse hc v1.\n'
core_v2=$'---\nname: herdr-core\ndescription: "local core policy"\n---\n\n## Local\n\nlocal core note\n\n<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/herdr-core.md を編集します。 -->\n\n# hc manual\n\nUse hc v2.\n'
app_v1=$'---\nname: herdr-app\ndescription: "local app policy"\n---\n\n<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/herdr-app.md を編集します。 -->\n\n# herdr-app manual\n\nUse herdr-app v1.\n'

assert "sync succeeds when both CLIs print their manuals" run_sync "$TMP/bin:$PATH"
assert "shared herdr-core skill puts the local overlay before the hc manual" \
  has_content "$DOTFILES/agent-shared/skills/herdr-core/SKILL.md" "$core_v1"
assert "shared herdr-app skill puts the local overlay before the herdr-app manual" \
  has_content "$DOTFILES/agent-shared/skills/herdr-app/SKILL.md" "$app_v1"

printf '# hc manual\n\nUse hc v2.\n' >"$MANUALS/hc.md"
run_sync "$TMP/bin:$PATH"
assert "a changed hc manual is taken in with the local overlay kept" \
  has_content "$DOTFILES/agent-shared/skills/herdr-core/SKILL.md" "$core_v2"

mkdir -p "$TMP/home/.claude/skills"
ln -s "$DOTFILES/agent-shared/skills/herdr-app" "$TMP/home/.claude/skills/herdr-app"
ln -s "$DOTFILES/agent-shared/skills/gone-skill" "$TMP/home/.claude/skills/gone-skill"
ln -s "$DOTFILES/agent-shared/skills/herdr-core" "$TMP/home/.claude/skills/my-herdr"
run_sync "$TMP/bin:$PATH"
assert "sync links generated herdr-core into a farm home" \
  has_content "$TMP/home/.claude/skills/herdr-core/SKILL.md" "$core_v2"
assert "sync cleans a dangling same-name farm link" bash -c 'test ! -L "$1"' bash "$TMP/home/.claude/skills/gone-skill"
assert "sync preserves a valid alias farm link" test -L "$TMP/home/.claude/skills/my-herdr"
rm -rf "$TMP/home/.claude/skills/herdr-core"
mkdir "$TMP/home/.claude/skills/herdr-core"
printf 'custom herdr\n' >"$TMP/home/.claude/skills/herdr-core/SKILL.md"
run_sync "$TMP/bin:$PATH"
assert "sync preserves a custom herdr-core copy in the farm" has_content "$TMP/home/.claude/skills/herdr-core/SKILL.md" "custom herdr
"
rm -rf "$TMP/home/.claude/skills/herdr-core"
mkdir "$TMP/home/.claude/skills/herdr-core"
printf 'prose mentioning herdr-skills.sh が生成します in a sentence.\n' >"$TMP/home/.claude/skills/herdr-core/SKILL.md"
run_sync "$TMP/bin:$PATH"
assert "sync preserves a prose-mentioned signature-like custom copy" \
  has_content "$TMP/home/.claude/skills/herdr-core/SKILL.md" "prose mentioning herdr-skills.sh が生成します in a sentence.
"
assert "prose custom copy stays a real directory" bash -c 'test -d "$1" && test ! -L "$1"' bash "$TMP/home/.claude/skills/herdr-core"
rm -rf "$TMP/home/.claude/skills/herdr-core"
mkdir -p "$TMP/old-herdr"
printf '<!-- この SKILL.md は herdr-skills.sh が生成します。直接編集せず、agent-shared/skill-overlays/herdr-core.md を編集します。 -->\nold generated\n' >"$TMP/old-herdr/SKILL.md"
ln -s "$TMP/old-herdr" "$TMP/home/.claude/skills/herdr-core"
run_sync "$TMP/bin:$PATH"
assert "sync replaces a stale generated link with the pool link" \
  bash -c '[ "$(readlink "$1")" = "$2" ]' bash "$TMP/home/.claude/skills/herdr-core" "$DOTFILES/agent-shared/skills/herdr-core"

: >"$MANUALS/hc.fail"
assert "sync reports failure when hc cannot print its manual" test_failure "$TMP/bin:$PATH"
assert "a failed hc keeps the previous herdr-core skill" \
  has_content "$DOTFILES/agent-shared/skills/herdr-core/SKILL.md" "$core_v2"
rm -f "$MANUALS/hc.fail"

: >"$MANUALS/hc.md"
assert "sync reports failure when hc prints an empty manual" test_failure "$TMP/bin:$PATH"
assert "an empty hc manual keeps the previous herdr-core skill" \
  has_content "$DOTFILES/agent-shared/skills/herdr-core/SKILL.md" "$core_v2"

# CLI が入っていない端末では、既存の skill を残して正常終了する。
mkdir -p "$TMP/no-herdr"
# 関数や alias ではなく実行ファイルを探す。
for tool in bash cat mktemp mv rm mkdir dirname; do
  ln -s "$(type -P "$tool")" "$TMP/no-herdr/$tool"
done
# Git Bash のコマンドは、起動したフォルダーにある MSYS の共有ライブラリを読む。
for dll in /usr/bin/msys-*.dll; do
  [ -e "$dll" ] || continue
  ln -s "$dll" "$TMP/no-herdr/${dll##*/}"
done
assert "sync succeeds without Herdr CLIs" run_sync "$TMP/no-herdr"
assert "a missing hc keeps the previous herdr-core skill" \
  has_content "$DOTFILES/agent-shared/skills/herdr-core/SKILL.md" "$core_v2"

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
