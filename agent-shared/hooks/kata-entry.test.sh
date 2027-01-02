#!/usr/bin/env bash
# kata-entry.sh が kata の入口の本文を欠けずに渡し、渡さない場合の条件も守ることを確かめる。
# 使い方: bash agent-shared/hooks/kata-entry.test.sh
set -u
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
hook="$here/kata-entry.sh"
root="$(cd "$here/../.." && pwd -P)"
unset AGENT_DELEGATED_SESSION T3CODE_THREAD_ID AGENT_RECOVERY_FILE
# Git Bash の ln -s は既定ではコピーになる
case "$(uname -s)" in MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;; esac
fail=0
check() { if [ "$2" = "$3" ]; then echo "ok: $1"; else echo "NG: $1"; fail=1; fi; }
# タグで囲まれた本文だけを取り出す
body() { sed '1,/^<kata-mode /d;/^<\/kata-mode>$/,$d'; }
source_body() { awk 'n>=2; /^---\r?$/ {n++}' "$1"; }

skill="$root/agent-shared/skills/kata/SKILL.md"
for agent in claude codex opencode antigravity; do
  # Windows では、Git Bash 以外のツールも開ける形のパスを渡す
  shown=; command -v cygpath >/dev/null 2>&1 && shown=$(cygpath -m "${skill%/SKILL.md}")
  if [ "$agent" = claude ]; then
    one=$(bash "$hook" claude </dev/null); two=$(bash "$hook" claude 2 </dev/null)
    # Claude Code は追加コンテキストが 1 万文字を超えると、先頭だけを残してファイルへ逃がす。
    for part in "$one" "$two"; do
      check "claude の各部が上限に収まる" yes "$([ "$(printf %s "$part" | LC_ALL=C wc -c)" -lt 10000 ] && echo yes)"
    done
    check "claude の旧前半の登録でも全文を渡す" "$one" "$(bash "$hook" claude 1 </dev/null)"
    check "claude の旧後半の登録から重ねて渡さない" "" "$two"
    got=$(body <<<"$one")
  else
    one=$(bash "$hook" "$agent" </dev/null)
    got=$(body <<<"$one")
  fi
  check "$agent が旧手順を指示しない" 0 "$(grep -cE 'playbook|kata-mode/SKILL' <<<"$one")"
  check "$agent が手順を一度だけ渡す" 1 "$(grep -c '^<kata-mode ' <<<"$one")"
  check "$agent に本文が欠けずに届く" yes "$([ -s "$skill" ] && [ "$got" = "$(source_body "$skill")" ] && echo yes)"
  check "$agent が子に親の手順を渡さない" "" "$(echo '{"agent_id":"worker"}' | bash "$hook" "$agent")"
  check "$agent に相対リンクの基準が届く" 1 "$(grep -cF "${shown:-${skill%/SKILL.md}}" <<<"$one")"
done

check "委譲された子には渡さない" "" "$(AGENT_DELEGATED_SESSION=1 bash "$hook" claude 1 </dev/null)"
check "T3 Code の委譲の子には渡さない" "" "$(T3CODE_THREAD_ID=thread:delegated-task:x bash "$hook" codex </dev/null)"
check "引数のない旧登録からは何も出さない" "" "$(bash "$hook" </dev/null)"

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/bin"; printf '#!/bin/sh\necho "C:/converted"\n' >"$tmp/bin/cygpath"; chmod +x "$tmp/bin/cygpath"
check "cygpath があれば変換したパスを渡す" 1 "$(PATH="$tmp/bin:$PATH" bash "$hook" codex </dev/null | grep -c '基準: C:/converted$')"
mkdir "$tmp/home"; ln -s "$here" "$tmp/home/hooks"
check "配備先の symlink から呼んでも本文が届く" 1 "$(bash "$tmp/home/hooks/kata-entry.sh" codex </dev/null | grep -c '^</kata-mode>')"
if command -v cygpath >/dev/null 2>&1; then
  check "C:/ 形式の symlink のパスから呼んでも本文が届く" 1 \
    "$(bash "$(cygpath -m "$tmp/home/hooks")/kata-entry.sh" codex </dev/null | grep -c '^</kata-mode>')"
fi
mkdir "$tmp/hooks"; cp "$hook" "$tmp/hooks/"
out=$(bash "$tmp/hooks/kata-entry.sh" claude 1 </dev/null); status=$?
check "本文を読めなくても起動を止めない" 0 "$status"
check "本文を読めないことを伝える" 1 "$(grep -c '読めませんでした' <<<"$out")"
exit $fail
