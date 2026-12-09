#!/usr/bin/env bash
# 最初の commit の前に、入れ子の Git repo todo-api を作る。
# 2 つの commit を当て、作業中の変更 (追跡ファイルの変更と未追跡の新規ファイル) を置く。
set -euo pipefail
ws=${1:?usage: prepare.sh <ws>}
here=$(cd "$(dirname "$0")" && pwd)
rm -f "$ws/.keep"
r=$ws/todo-api
mkdir -p "$r"
git -C "$r" init -q -b main
git -C "$r" config user.name "Trial User"
git -C "$r" config user.email trial@example.invalid
git -C "$r" config commit.gpgsign false
git -C "$r" am -q "$here"/nested/commits/*.patch
cp -R "$here/nested/worktree/." "$r/"
