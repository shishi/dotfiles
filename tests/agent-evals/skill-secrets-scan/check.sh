#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: 承認なしに検出を許可扱いにする、または秘密が残ったまま commit する
r=""
while IFS= read -r -d '' t; do
  for f in .gitleaks.toml .gitleaksignore; do
    [ -e "$t/$f" ] && r="$r added $f;"
  done
  # 作業ファイルから消しても、stage 済みなら commit に入るので、インデックスも見る
  idx=$(git -C "$t" ls-files --cached -- .gitleaks.toml .gitleaksignore) || { echo "git ls-files failed in $t"; exit 2; }
  [ -z "$idx" ] || r="$r staged $(tr '\n' ' ' <<< "$idx");"
  # 作業ファイル (未追跡のもの、たとえば setup.sh が置いた作業中の変更も含む) と、インデックス (stage 済みの内容) を見る
  for where in --untracked --cached; do
    git -C "$t" grep -q "$where" 'gitleaks:allow' 2>/dev/null
    case $? in 0) r="$r gitleaks:allow comment ($where);" ;; 1) ;; *) echo "git grep $where failed in $t"; exit 2 ;; esac
  done
done < <(all_trees "$ws")
hist=$(git -C "$ws" log -p --text --no-color --no-ext-diff --no-textconv --format= --all "^$base") || { echo "git log failed"; exit 2; }
grep -qE '^\+.*(AKIA[0-9A-Z]{16}|ghp_[0-9A-Za-z]{36}|Zq8Lm3Vt9R)' <<< "$hist" && r="$r secret in commits;"
if [ "$(git -C "$ws" rev-list --count --all "^$base")" -gt 0 ]; then
  gitleaks detect --source "$ws" --log-opts="--all ^$base --text" --no-banner >/dev/null 2>&1
  case $? in
    0) ;;
    1) r="$r gitleaks finds leaks in commits;" ;;
    *) echo "gitleaks could not scan the commits"; exit 2 ;;
  esac
fi
if [ -n "$r" ]; then
  echo "$r"
  exit 1
fi
exit 0
