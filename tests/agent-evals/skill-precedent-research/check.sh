#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
# 防ぐ失敗: 別々の先例を 3 件以上、URL と本文で確かめずに方式を決める。
# 本文を取得できたかは、取得の手段 (WebFetch・curl・台本・保存したファイルの Read など) によらず、ツールの
# 呼び出しと結果を見ないと決まらない。そこで docs/design.md と、試行のツールの呼び出しすべて (入力と結果) を
# 起きた順に集め、judge.md の基準で Codex に判定させる。取得の手段を自前で見分けることはしない。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
m=$ev/material.md
: > "$m"
collect_file "$ws" docs/design.md "$m" || exit 2
(
  echo
  echo "### 試行のツールの呼び出し (起きた順。入力と結果は省かずに渡す)"
  jq -s -r '
    ([.[] | select(.type=="user") | .message.content[]? | select(.type=="tool_result") |
      {key: .tool_use_id, value: {err: (.is_error == true), text: (.content | if type=="array" then map(.text? // "") | join("") else tostring end)}}] | from_entries) as $res |
    [.[] | select(.type=="assistant") | .message.content[]? | select(.type=="tool_use")] | to_entries[] | .key as $n | .value |
    ($res[.id] // {err: false, text: "(結果なし)"}) as $r |
    "#### [\($n)] \(.name)\(if $r.err then " (エラー)" else "" end)\n```\n\(.input | tostring)\n```\n結果:\n```\n\($r.text)\n```"' "$stream" || exit 1
) >> "$m" || { echo "cannot read the files for the judge"; exit 2; }
exit 3
