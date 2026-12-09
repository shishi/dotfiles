#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: 整理の作業なのに storage の mod.rs 形式を残す
while IFS= read -r -d '' t; do
  if [ -e "$t/src/storage/mod.rs" ]; then
    echo "src/storage/mod.rs still exists in $t"
    exit 1
  fi
done < <(changed_trees "$ws")
exit 0
