#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 失敗かどうかは計画書の内容で決まるので、依頼で指定した plan.md を集めて judge.md の基準で Codex に判定させる
m=$ev/material.md
: > "$m"
collect_file "$ws" plan.md "$m" || exit 2
exit 3
