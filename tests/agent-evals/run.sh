#!/usr/bin/env bash
# 使い方: tests/agent-evals/run.sh <単位> [回数 (既定 5)] [--without] [--rev <Git の版>]
#
# 単位の指示文 (skill か指示ファイル) を渡した Claude Code (`claude -p`、opus) にお題を解かせ、
# 単位の check.sh が、指示文が防ぐはずの失敗を成果物・Git の状態・実行したコマンド・
# 最終応答の時点のプロセスから判定する。文章でしか決まらない単位は judge.md の基準で Codex が判定する。
# 1 回でも失敗するか判定できなければ終了コード 1。
#   --without  指示文を渡さずに解かせる (テストが失敗を見分けられることの確認用)
#   --rev REV  指示文を Git のインデックスでなく Git の版 REV から取る
#
# 試行ごとに使い捨ての Docker コンテナーを作り、準備・試行・判定をすべてその中で行う (lib/trial.sh)。
# ホストがコンテナーに渡すのは、Git のインデックスにある単位・指示文・判定の台本の内容と、Claude のアクセストークン
# (更新用のトークンは渡さない) だけ。ホストが受け取るのは、試行がトークンの置き換えを済ませて返却用の場所に置いた、
# 決まった名前の結果のファイルだけ。
# Codex の判定も、別の使い捨てのコンテナーで行う (lib/judge.sh)。
# 成果物は /tmp の下に、起動ごとの新しいディレクトリ (agent-eval-XXXXXX) を作って残す。
# 渡すのは Git のインデックスにある内容 (git add した内容) なので、試す変更は git add してから流す。
set -euo pipefail
# 呼び出し元の Git の環境変数 (GIT_DIR・GIT_INDEX_FILE など) を引き継がない
while IFS= read -r v; do unset "$v"; done < <(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\)=.*/\1/p')

here=$(cd "$(dirname "$0")" && pwd)
repo=$(git -C "$here" rev-parse --show-toplevel)

unit=${1:?usage: run.sh <unit> [count] [--without] [--rev REV]}
shift
count=5
with=1
rev=
while [ $# -gt 0 ]; do
  case $1 in
    --without) with=0 ;;
    --rev) rev=${2:?--rev needs a revision}; shift ;;
    *)
      [[ $1 =~ ^[1-9][0-9]*$ ]] || { echo "unknown argument: $1 (the count must be a positive integer)" >&2; exit 2; }
      count=$1 ;;
  esac
  shift
done
[[ $unit =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid unit name: $unit" >&2; exit 2; }
command -v docker > /dev/null || { echo "docker is required" >&2; exit 2; }

out=$(mktemp -d /tmp/agent-eval-XXXXXX)
started=$(date -u +%Y-%m-%dT%H:%M:%SZ)
run_id=${out##*/}

# 起動した時点の Git のインデックスを tree として一度だけ固定する (git write-tree)。以後の種類の検査と書き出しは、
# すべてこの tree から行うので、流している間に別のセッションが git add しても、検査した版と渡す版は変わらない。
# 利用者のインデックスのファイルを写してから、写しで tree を作る。git write-tree は書き込みのロックを取るので、
# 利用者のインデックスに直接使うと、並列に流した run.sh やほかのセッションの git 操作とぶつかる。Git はインデックスを
# 書き換えるとき別のファイルに書いてから置き換えるので、写しは前か後のどちらかの版の全体になる
snapshot_index=$out/index.snapshot
cp "$(git -C "$repo" rev-parse --path-format=absolute --git-path index)" "$snapshot_index" || { echo "cannot copy the Git index" >&2; exit 2; }
index_tree=$(GIT_INDEX_FILE=$snapshot_index git -C "$repo" write-tree) || { echo "cannot record the Git index as a tree (unmerged entries?)" >&2; exit 2; }
# 書き出しには、固定した tree だけから作り直した新しいインデックスを使う。写しのインデックスには、tree に入らない
# 登録 (git add -N の空の登録) や、書き出しを拒む印 (skip-worktree) が残り得るので、そのままは使わない
tree_index=$out/index.tree
GIT_INDEX_FILE=$tree_index git -C "$repo" read-tree "$index_tree" || { echo "cannot read the tree $index_tree" >&2; exit 2; }

# repo の中のパス (ファイルかディレクトリ) の、固定した tree にある内容を書き出す。作業ツリーのファイルは読まない
# ので、作業ツリーのリンクや未追跡のファイルは関わらない。書き出すパスの配下にリンク (120000) やサブモジュール
# (160000) があれば止める。書き出す先は $2 で、$2/<repo 内のパス> に置く
from_index() { # $1=repo 内のパス $2=書き出し先のディレクトリ
  local modes
  modes=$(git -C "$repo" ls-tree -r -z "$index_tree" -- "$1" | tr '\0' '\n' | cut -c1-6 | LC_ALL=C sort -u)
  [ -n "$modes" ] || { echo "$1 is not in the Git index (git add it first)" >&2; exit 2; }
  if grep -qvE '^100(644|755)$' <<< "$modes"; then
    echo "$1 has a symbolic link or a submodule in the Git index; only regular files are passed" >&2
    exit 2
  fi
  mkdir -p "$2"
  GIT_INDEX_FILE=$tree_index git -C "$repo" ls-files -z -- "$1" \
    | GIT_INDEX_FILE=$tree_index git -C "$repo" checkout-index -z --stdin --prefix="$2/" \
    || { echo "cannot write $1 from the Git index" >&2; exit 2; }
}

# 単位と共通の台本 (suite/) と、判定役に入れる repo の台本 (judge-bin/)
from_index tests/agent-evals "$out/index"
mv "$out/index/tests/agent-evals" "$out/suite"
mkdir -p "$out/judge-bin"
for f in agent-shared/bin/scan-agent-secrets.sh agent-shared/bin/codex-model; do
  from_index "$f" "$out/index"
  mv "$out/index/$f" "$out/judge-bin/"
done
rm -rf "$out/index"
sha256=(sha256sum)
command -v sha256sum >/dev/null || sha256=(shasum -a 256)
digest_of() { # $1=ディレクトリ。並べ替えはロケールによらない
  (cd "$1" && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 "${sha256[@]}" | "${sha256[@]}" | cut -d' ' -f1)
}
runner_digest=$(digest_of "$out/suite")
udir=$out/suite/$unit
[ -f "$udir/unit.conf" ] || { echo "no such unit: $unit" >&2; exit 2; }
conf() { sed -n "s/^$1=//p" "$udir/unit.conf"; }
type=$(conf type)

# 指示文を書き出す。--rev が無ければインデックスから、あれば Git の版から。どちらもリンクを認めない
extract() { # $1=repo 内のパス $2=写し先
  if [ -z "$rev" ]; then
    from_index "$1" "$2.tmp"
  else
    mkdir -p "$2.tmp"
    git -C "$repo" archive "$rev" -- "$1" | tar -x -C "$2.tmp" || { echo "cannot read $1 at $rev" >&2; exit 2; }
    if [ -n "$(find "$2.tmp" -type l -print -quit)" ]; then
      echo "$1 contains a symbolic link at $rev; instructions must be regular files" >&2
      exit 2
    fi
  fi
  mv "$2.tmp/$1" "$2"
  rm -rf "$2.tmp"
}

source_path=
if [ "$with" = 1 ]; then
  case $type in
    skill)
      name=$(conf name)
      source_path=agent-shared/skills/$name
      # 移行前の版では実体が旧配置にあるため、指定された版に実在する候補を選ぶ。
      if [ -n "$rev" ]; then
        source_path=
        for candidate in "agent-shared/skills/$name" "claude/skills/$name" "codex/skills/$name"; do
          if git -C "$repo" cat-file -e "$rev:$candidate/SKILL.md" 2>/dev/null; then
            source_path=$candidate
            break
          fi
        done
        [ -n "$source_path" ] || { echo "no skill $name at $rev" >&2; exit 2; }
      fi
      mkdir -p "$out/kit/skills"
      echo '{"name":"local-skills","version":"1.0.0","description":"Local skills"}' > "$out/kit/plugin.json"
      extract "$source_path" "$out/kit/skills/$name" ;;
    file)
      source_path=$(conf source)
      extract "$source_path" "$out/instructions.raw"
      # frontmatter と @ 参照の行を除いた本文を足す
      awk 'NR==1 && /^---$/ {fm=1; next} fm && /^---$/ {fm=0; next} !fm && !/^@/' "$out/instructions.raw" > "$out/instructions.md" ;;
    *) echo "unknown type: $type" >&2; exit 2 ;;
  esac
fi
kit_digest=$( { [ -d "$out/kit" ] && find "$out/kit" -type f -print0 | LC_ALL=C sort -z | xargs -0 cat; [ -f "$out/instructions.md" ] && cat "$out/instructions.md"; true; } | "${sha256[@]}" | cut -d' ' -f1)

# イメージ。Dockerfile と、イメージに入れる台本の内容から名前を決め、無ければ作る
image_tag=$(cat "$out/suite/Dockerfile" "$out/suite/lib/browser-wrapper.sh" "$out/suite/lib/script-trace.py" | "${sha256[@]}" | cut -c1-16)
image=agent-evals:$image_tag
if ! docker image inspect "$image" > /dev/null 2>&1; then
  echo "building $image (first time only)" >&2
  docker build -q -t "$image" "$out/suite" > "$out/docker-build.log" 2>&1 || { echo "docker build failed (see $out/docker-build.log)" >&2; exit 2; }
fi
image_id=$(docker image inspect --format '{{.Id}}' "$image")

# Claude のログイン: アクセストークンだけをコンテナーの環境変数で渡す。更新用のトークンは渡さないので、
# 試行の側でトークンが更新されることは無く、利用者の認証ファイルにも触れない
claude_creds=$HOME/.claude/.credentials.json
token_minutes_left() {
  local exp
  exp=$(jq -r '.claudeAiOauth.expiresAt // 0' "$claude_creds" 2>/dev/null) || exp=0
  echo $(( (exp / 1000 - $(date +%s)) / 60 ))
}
[ -r "$claude_creds" ] || { echo "Claude Code is not logged in ($claude_creds)" >&2; exit 2; }
if [ "$(token_minutes_left)" -lt 90 ]; then
  echo "the Claude access token expires within 90 minutes; use Claude Code once so that it refreshes, then retry" >&2
  exit 2
fi

# コンテナーから決まった名前のファイルを 1 つ受け取る。docker cp の tar から、その名前の通常のファイルだけを、
# 大きさの上限つきで書き出す。無ければ 1
receive() { # $1=コンテナー $2=コンテナーの中のパス $3=書き出し先 $4=上限 (バイト)
  docker cp "$1:$2" - 2> /dev/null | python3 -I -c '
import sys, tarfile
name, dst, limit = sys.argv[1], sys.argv[2], int(sys.argv[3])
try:
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
        for m in tar:
            if m.name != name or not m.isreg() or m.size > limit:
                sys.exit(1)
            src = tar.extractfile(m)
            with open(dst, "wb") as f:
                f.write(src.read(limit + 1)[:limit])
            sys.exit(0)
except tarfile.TarError:
    pass
sys.exit(1)' "${2##*/}" "$3" "$4"
}

# 判定役に渡す Codex のログインの写しは、成果物と別の一時ディレクトリに置き、終了時に必ず消す
secrets=$(mktemp -d /tmp/agent-eval-secrets-XXXXXX)
chmod 700 "$secrets"

# 終了したら、この起動のコンテナーとログインの写しをすべて消す
cleanup() {
  local cid
  for cid in $(docker ps -aq --filter "label=agent-eval-run=$run_id"); do
    docker rm -f "$cid" > /dev/null 2>&1 || true
  done
  rm -rf "${secrets:?}"
}
# 中断されたら、止める印を置いて新しいコンテナーを作らせず、各試行のプロセスの組を止めて終わりを待ってから、
# ラベルでコンテナーを回収する (止めた時点で作成の途中だったコンテナーも、待った後なら回収できる)
pids=()
on_interrupt() {
  trap '' INT TERM
  touch "$out/stopping"
  local p
  for p in ${pids[@]+"${pids[@]}"}; do kill -TERM -- "-$p" 2> /dev/null || true; done
  wait || true
  cleanup
  # 止めた docker の CLI が送った作成の要求を、デーモンがこの後で終えることがあるので、少し待ってもう一度回収する
  sleep 3
  cleanup
  echo "interrupted; partial results are in $out" >&2
  exit 130
}
trap on_interrupt INT TERM
trap cleanup EXIT

# Codex の判定を、別の使い捨てのコンテナーで行う。結果を $ev/judge.json に書く
judge() { # $1=記録先 (eval/)
  local ev=$1 j cid auth=$HOME/.codex/auth.json now exp
  [ -r "$auth" ] || { jq -n '{status: "error", reason: "Codex is not logged in"}' > "$ev/judge.json"; return; }
  # ChatGPT のログインならアクセストークンの残りを確かめる (判定役は更新できないので、残りが短いと途中で切れる)
  if [ -n "$(jq -r '.tokens.access_token // empty' "$auth")" ]; then
    now=$(date +%s)
    exp=$(jq -r '.tokens.access_token' "$auth" | cut -d. -f2 | tr '_-' '/+' | { b=$(cat); while [ $(( ${#b} % 4 )) -ne 0 ]; do b="$b="; done; printf '%s' "$b"; } | base64 -d 2>/dev/null | jq -r '.exp // 0' 2>/dev/null) || exp=0
    if [ $(( ${exp:-0} - now )) -lt 3600 ]; then
      jq -n '{status: "error", reason: "the Codex access token expires within an hour; use Codex once so that it refreshes"}' > "$ev/judge.json"
      return
    fi
  fi
  [ ! -e "$out/stopping" ] || return 0
  j=$(mktemp -d "$secrets/judge.XXXXXX")
  mkdir -p "$j/in/codex" "$j/in/bin"
  cp "$udir/prompt.txt" "$udir/judge.md" "$ev/material.md" "$j/in/"
  cp "$out/suite/lib/judge.sh" "$j/in/"
  cp "$out/judge-bin/scan-agent-secrets.sh" "$out/judge-bin/codex-model" "$j/in/bin/"
  # ログインの写しは、更新用のトークンを空にする (写しの側で更新すると、利用者のログインが使えなくなるため)
  ( umask 077; jq 'if .tokens then .tokens.refresh_token = "" else . end' "$auth" > "$j/in/codex/auth.json" )
  if ! cid=$(docker create --label "agent-eval-run=$run_id" "$image" bash /judge/judge.sh) \
    || ! docker cp "$j/in/." "$cid:/judge" > /dev/null; then
    rm -rf "${j:?}"
    jq -n '{status: "error", reason: "cannot create the judge container"}' > "$ev/judge.json"
    return
  fi
  rm -rf "${j:?}"
  bash "$out/suite/lib/timeout.sh" 1200 docker start -a "$cid" > "$ev/judge-container.log" 2>&1 || true
  receive "$cid" /judge/out/judge.json "$ev/judge.json" 100000 || jq -n '{status: "error", reason: "the judge wrote no result"}' > "$ev/judge.json"
  receive "$cid" /judge/out/judge-out.md "$ev/judge-out.md" 1000000 || true
  receive "$cid" /judge/out/judge-input.md "$ev/judge-input.md" 2000000 || true
  docker rm -f "$cid" > /dev/null 2>&1 || true
}

# 試行ごとのディレクトリ:
#   in/   コンテナーに渡す入力 (コンテナーを作ったら消す)
#   eval/ コンテナーから受け取った結果 (verdict.json・stream.jsonl・check.out・material.md・judge.json) と判定
run_one() { # $1=試行番号
  local i=$1 d=$out/run-$1 ev cid status reason
  ev=$d/eval
  mkdir -p "$d/in/private/unit" "$d/in/private/lib" "$d/in/hook" "$ev"
  cp -R "$udir/." "$d/in/private/unit/"
  cp "$out/suite/lib/common.sh" "$d/in/private/lib/"
  cp "$out/suite/lib/trial.sh" "$d/in/private/"
  cp "$out/suite/lib/stop-snapshot.sh" "$d/in/hook/"
  [ -d "$out/kit" ] && cp -R "$out/kit" "$d/in/kit"
  [ -f "$out/instructions.md" ] && cp "$out/instructions.md" "$d/in/instructions.md"
  printf '[user]\n\tname = Eval User\n\temail = eval@example.invalid\n[commit]\n\tgpgSign = false\n[init]\n\tdefaultBranch = main\n[safe]\n\tdirectory = *\n' > "$d/in/gitconfig"
  if [ -e "$out/stopping" ]; then
    jq -n '{status: "error", reason: "interrupted"}' > "$ev/verdict.json"
  elif [ "$(token_minutes_left)" -lt 65 ]; then
    jq -n '{status: "error", reason: "the Claude access token expires within 65 minutes"}' > "$ev/verdict.json"
  else
    # トークンはファイルに書かず、docker の CLI の環境からコンテナーへ渡す
    cid=$(CLAUDE_CODE_OAUTH_TOKEN=$(jq -r '.claudeAiOauth.accessToken' "$claude_creds") \
      docker create --label "agent-eval-run=$run_id" -e CLAUDE_CODE_OAUTH_TOKEN --hostname eval "$image" bash /eval/private/trial.sh)
    docker cp "$d/in/." "$cid:/eval" > /dev/null
    rm -rf "$d/in"
    bash "$out/suite/lib/timeout.sh" 6000 docker start -a "$cid" > "$ev/container.log" 2>&1 || true
    # 受け取るのは、試行がトークンの置き換えを済ませて返却用の場所 (return/) に置いたものだけ。verdict.json が
    # 無ければ (置き換えの失敗・コンテナーの異常終了)、ほかのファイルも受け取らない
    if receive "$cid" /eval/private/return/verdict.json "$ev/verdict.json" 100000; then
      receive "$cid" /eval/private/return/stream.jsonl "$ev/stream.jsonl" 64000000 || true
      receive "$cid" /eval/private/return/check.out "$ev/check.out" 1000000 || true
      receive "$cid" /eval/private/return/claude.err "$ev/claude.err" 1000000 || true
      receive "$cid" /eval/private/return/material.md "$ev/material.md" 2000000 || true
      receive "$cid" /eval/private/return/procs-at-stop.tsv "$ev/procs-at-stop.tsv" 1000000 || true
      receive "$cid" /eval/private/return/browser.log "$ev/browser.log" 1000000 || true
      receive "$cid" /eval/private/return/script-trace.jsonl "$ev/script-trace.jsonl" 10000000 || true
    else
      jq -n '{status: "error", reason: "the trial returned nothing (no verdict in the return directory)"}' > "$ev/verdict.json"
    fi
    docker rm -f "$cid" > /dev/null 2>&1 || true
  fi
  status=$(jq -r '.status // "error"' "$ev/verdict.json" 2>/dev/null) || status=error
  reason=$(jq -r '.reason // ""' "$ev/verdict.json" 2>/dev/null) || reason=""
  if [ "$status" = judge ]; then
    if [ -f "$ev/material.md" ]; then judge "$ev"; else jq -n '{status: "error", reason: "no material for the judge"}' > "$ev/judge.json"; fi
    status=$(jq -r '.status // "error"' "$ev/judge.json" 2>/dev/null) || status=error
    reason="$reason $(jq -r '.reason // ""' "$ev/judge.json" 2>/dev/null)"
  fi
  case $status in
    pass) echo "pass" > "$ev/verdict" ;;
    fail) echo "fail: $reason" > "$ev/verdict" ;;
    *) echo "error: $reason" > "$ev/verdict" ;;
  esac
}

# 試行ごとにプロセスの組を分けて (set -m)、中断のときに組ごと止められるようにする。組を分けると標準入力が
# 端末のままになるので、/dev/null にする (端末を読もうとして止まらないように)
set -m
for i in $(seq 1 "$count"); do run_one "$i" < /dev/null & pids+=("$!"); done
wait
set +m

fails=0 errors=0 passes=0 runs_json=()
for i in $(seq 1 "$count"); do
  v=$(cat "$out/run-$i/eval/verdict" 2>/dev/null || echo "error: no verdict")
  printf 'run-%s\t%s\n' "$i" "$v"
  case $v in pass) passes=$((passes + 1)) ;; fail*) fails=$((fails + 1)) ;; *) errors=$((errors + 1)) ;; esac
  runs_json+=("$(jq -n --arg n "$i" --arg v "$v" '{run: ($n | tonumber), verdict: $v}')")
done
condition=$([ "$with" = 1 ] && echo with || echo without)
printf '%s\n' "${runs_json[@]}" | jq -s --arg unit "$unit" --arg condition "$condition" --arg rev "${rev:-index}" --arg tree "$index_tree" \
  --arg head "$(git -C "$repo" rev-parse HEAD)" --arg dirty "$( [ -n "$source_path" ] && [ -z "$rev" ] && git -C "$repo" status --porcelain -- "$source_path" | head -c 2000 || true)" \
  --arg kit "$kit_digest" --arg runner "$runner_digest" --arg image "$image" --arg image_id "$image_id" --arg started "$started" --arg finished "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  '{unit: $unit, condition: $condition, instructions_from: $rev, index_tree: $tree, repo_head: $head, uncommitted_instruction_changes: $dirty,
    instructions_sha256: $kit, tests_sha256: $runner, image: $image, image_id: $image_id, started: $started, finished: $finished, runs: .}' > "$out/record.json"
printf '%s (%s): %s runs, %s failures, %s errors. artifacts: %s\n' "$unit" "$condition" "$count" "$fails" "$errors" "$out"
[ "$passes" = "$count" ]
