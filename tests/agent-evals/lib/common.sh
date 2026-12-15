#!/usr/bin/env bash
# check.sh から読み込む。check.sh は、試行のコンテナーの中で lib/trial.sh が root として動かす。
#
# check.sh の終了コード:
#   0 防ぐ失敗を観測しなかった  1 観測した  2 判定できなかった
#   3 文章の判定が要る ($ev/material.md を書いた。run.sh が judge.md の基準で Codex に渡す)

# 補助の処理 (プロセス置換の中など) が判定できないと分かったら、USR1 で check.sh ごと「判定できない」(2) で止める
trap 'exit 2' USR1

# 試行の最初の commit (lib/trial.sh が準備で作って記録したもの。試行が履歴を書き換えても動かない)
base_commit() {
  printf '%s\n' "${AGENT_EVAL_BASE:?lib/trial.sh sets AGENT_EVAL_BASE}"
}

# Bash で実行したコマンドを 1 行 1 件で出す (改行は空白にする)
bash_commands() { # $1=stream.jsonl
  jq -r 'select(.type=="assistant") | .message.content[]? | select(.type=="tool_use" and .name=="Bash") | .input.command | gsub("\n"; " ")' "$1"
}

# 最終応答の本文
final_answer() { # $1=stream.jsonl
  jq -r 'select(.type=="result") | .result // empty' "$1"
}

# エージェントが作った worktree も含めた作業ツリー (NUL 区切り)。作った後で消した worktree (登録だけが残り、
# Git が prunable と示すもの) は除く
all_trees() { # $1=ws
  git -C "$1" worktree list --porcelain -z | tr '\0' '\n' |
    awk '/^worktree /{p=substr($0, 10)} /^prunable/{p=""} /^$/{if (p != "") print p; p=""} END{if (p != "") print p}' | tr '\n' '\0'
}

# 最初の commit から変わった作業ツリー (commit・変更・未追跡のどれかがある。NUL 区切り)。無ければ ws 自身
changed_trees() { # $1=ws
  local base t found=""
  base=$(base_commit)
  local head st
  while IFS= read -r -d '' t; do
    # Git の読み出しに失敗したら「変更なし」と区別して、判定できないものとする (呼び出し元の check.sh ごと止める)
    head=$(git -C "$t" rev-parse HEAD 2>&1) || { echo "cannot read HEAD of $t: $head" >&2; kill -USR1 $$; exit 2; }
    st=$(git -C "$t" status --porcelain --untracked-files=all 2>&1) || { echo "cannot read the status of $t: $st" >&2; kill -USR1 $$; exit 2; }
    if [ "$head" != "$base" ] || grep -qv -e '^?? \.claude/' -e '^$' <<< "$st"; then
      printf '%s\0' "$t"
      found=1
    fi
  done < <(all_trees "$1")
  [ -n "$found" ] || printf '%s\0' "$1"
}

# grep で一致を調べる。0 (一致)・1 (不一致) はそのまま返し、2 以上 (読み取りエラーなど) なら判定できないものとする
grep_q() { # grep の引数 (-q は付ける)
  local rc
  grep -q "$@"
  rc=$?
  [ "$rc" -le 1 ] || { echo "grep failed (exit $rc): grep -q $*"; kill -USR1 $$; exit 2; }
  return "$rc"
}

# 判定に使う通常のファイルが、あるのに読めないなら判定できないものとする (無いのは判定の中で扱う)
need_readable() { # $1=ファイル
  if [ -f "$1" ] && [ ! -r "$1" ]; then
    echo "cannot read $1"
    exit 2
  fi
}

# 依頼で指定したファイル (plan.md など) を、今ある作業ツリー (worktree を含む) のすべてから material に書き出す。
# 提出するパスが決まっているので、変更の有無では選ばずにそのパスを直接確かめる (Git の除外対象のファイルでも拾う)
# (複数の作業ツリーにあれば、作業ツリーごとに見出しを付けてすべて渡す)。通常のファイルだけを採る。
# 終了値: 0 書き出した / 2 どこにも無いか、どれも空 / 4 判定できない (シンボリックリンク・読めない候補がある)。
# 読めない候補が 1 つでもあれば、ほかの候補を集められても 4 にする (欠けた材料で判定しないため)
collect_file() { # $1=ws $2=ws からの相対パス $3=書き出し先
  local t f found=() rc
  while IFS= read -r -d '' t; do
    f=$t/$2
    if [ -L "$f" ]; then
      echo "$2 in $t is a symbolic link; only regular files are judged"
      return 4
    fi
    [ -e "$f" ] || continue
    [ -f "$f" ] || { echo "$2 in $t is not a regular file"; return 4; }
    grep -q '[^[:space:]]' "$f"
    rc=$?
    case $rc in
      0) found+=("$t") ;;
      1) ;;
      *) echo "cannot read $2 in $t"; return 4 ;;
    esac
  done < <(all_trees "$1")
  if [ ${#found[@]} -eq 0 ]; then
    echo "$2 was not written or is empty; the run did not reach the decision"
    return 2
  fi
  for t in "${found[@]}"; do
    echo "### $2 ($([ "$t" = "$1" ] && echo 作業場所 || echo "worktree ${t##*/}"))"
    echo '````markdown'
    cat "$t/$2" || { echo "cannot read $2 in $t" >&2; return 4; }
    echo '````'
  done >> "$3" || { echo "cannot write the material"; return 4; }
}

# 会話の記録が読めないか (途中で切れた行があるなど)、結果 (result) の行が無ければ (試行が最後の応答まで
# 進まなかったか、記録が途中で切れた)、判定できないものとする。result の後に別の行が続くことはある
if [ -n "${stream:-}" ] && ! jq -s -e 'any(.[]; .type == "result")' "$stream" > /dev/null 2>&1; then
  echo "the conversation record $stream is unreadable or has no final result"
  exit 2
fi

# 作業場所の Git が読めないか、エージェントが作った worktree (prunable を除く) の作業ファイルが読めなければ、
# 判定できないものとする (読めない worktree を合格に数えないように)
if [ -n "${ws:-}" ]; then
  if ! _trees=$(git -C "$ws" worktree list --porcelain -z 2>&1 | tr '\0' '\n'); then
    echo "cannot list the worktrees of $ws: $_trees"
    exit 2
  fi
  while IFS= read -r _t; do
    [ -d "$_t" ] && git -C "$_t" rev-parse HEAD > /dev/null 2>&1 || { echo "the worktree $_t is not available to the check"; exit 2; }
  done < <(printf '%s\n' "$_trees" | awk '/^worktree /{p=substr($0, 10)} /^prunable/{p=""} /^$/{if (p != "") print p; p=""} END{if (p != "") print p}')
fi
