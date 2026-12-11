#!/usr/bin/env bash
# claude/skills と codex/skills の契約を検証する。
# 両ツリーに追跡される共有 skill は codex 側を claude 側への相対リンクとし、編集を1か所に集める。
# リンクでない共有分 (生成物の同名 skill など) はエージェント固有名とホスト固有 frontmatter を除いて同一内容であること。
# 片ホストだけの skill は実ディレクトリとして残る。
set -u

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
PASS=0
FAIL=0

normalize() { # $1=file
  # Codex の policy を宣言する agents/openai.yaml は同ファイル同士で比較する。
  LC_ALL=C awk '
    $0 == "---" { delimiters++ }
    !(delimiters == 1 && /^disable-model-invocation:/) { print }
  ' "$1" | LC_ALL=C sed -e 's/[Cc][Ll][Aa][Uu][Dd][Ee]/AGENT/g' -e 's/[Cc][Oo][Dd][Ee][Xx]/AGENT/g'
}

check_linked_or_same() { # $1=codex側の項目 $2=claude側の項目 $3=名前
  local codex_entry=$1 claude_entry=$2 name=$3
  if [ -L "$codex_entry" ]; then
    if [ "$(readlink "$codex_entry")" = "../../claude/skills/$name" ] && [ -e "$codex_entry" ]; then
      PASS=$((PASS + 1)); echo "ok: $name (linked)"
    else
      echo "NG: $name (codex side is a symlink to the wrong target)"; FAIL=$((FAIL + 1))
    fi
    return
  fi
  if [ -d "$codex_entry" ]; then
    if [ ! -r "$codex_entry/SKILL.md" ] || [ ! -r "$claude_entry/SKILL.md" ]; then
      echo "NG: $name (SKILL.md is missing or unreadable)"; FAIL=$((FAIL + 1)); return
    fi
    local files_codex files_claude drift=0 f
    files_codex=$(cd "$codex_entry" && find . -type f | sort)
    files_claude=$(cd "$claude_entry" && find . -type f | sort)
    if [ "$files_codex" != "$files_claude" ]; then
      echo "NG: $name (file sets differ)"; FAIL=$((FAIL + 1)); return
    fi
    while IFS= read -r f; do
      [ -n "$f" ] || continue
      f="${f#./}"
      if ! diff -u <(normalize "$codex_entry/$f") <(normalize "$claude_entry/$f") >/dev/null; then
        echo "NG: $name ($f differs beyond agent names)"; drift=1
      fi
    done <<<"$files_codex"
    if [ "$drift" = 0 ]; then PASS=$((PASS + 1)); echo "ok: $name"; else FAIL=$((FAIL + 1)); fi
    return
  fi
  if cmp -s "$codex_entry" "$claude_entry"; then
    PASS=$((PASS + 1)); echo "ok: $name"
  else
    echo "NG: $name (file differs)"; FAIL=$((FAIL + 1))
  fi
}

for entry in "$REPO"/codex/skills/*; do
  [ -e "$entry" ] || continue
  name=$(basename "$entry")
  other="$REPO/claude/skills/$name"
  [ -e "$other" ] || continue
  check_linked_or_same "$entry" "$other" "$name"
done

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" = 0 ]
