#!/usr/bin/env bash
# 試行のコンテナーの中で root として動く。run.sh がコンテナーを作り、入力を /eval に入れてから起動する。
#   /eval/private/  root だけが読める: 単位の写し (unit/)・判定の共通の台本 (lib/)・結果 (out/)・返却用 (return/)
#   /eval/kit/      skill 1 本だけの plugin (skill の単位)。/eval/instructions.md (指示ファイルの単位)
#   /eval/hook/     Stop hook の台本
#   /eval/trial/    試行が書く記録 (プロセスの一覧・ブラウザーの起動)
#   /work           お題の作業場所
# 準備・試行・判定をこの順に行い、/eval/private/out/ に結果を書く。終わったら、out/ のすべてのファイルから Claude の
# アクセストークンの値を置き換え (Codex に送る材料にも入れないため)、置き換えがすべて成功したときだけ out/ を
# 返却用の /eval/private/return/ へ移す。ホストは return/ にある決まった名前のファイルだけを受け取る
# (docs/agent-evals.md の「受け取るファイル」)。置き換えに失敗したときやコンテナーが途中で止まったときは return/ が
# 無いので、ホストは何も受け取らない。
set -uo pipefail
P=/eval/private
U=$P/unit
OUT=$P/out
# 単位の写し・判定の台本・結果は root だけが読める (試行から判定基準や判定の台本を読めないように)
chown -R root:root /eval && chmod 755 /eval && chmod 700 "$P" && chmod -R a+rX /eval/hook /eval/gitconfig
[ -d /eval/kit ] && chmod -R a+rX /eval/kit
[ -f /eval/instructions.md ] && chmod a+r /eval/instructions.md
mkdir -p "$OUT" "$P/check" /eval/trial /work
# この台本の出力も out/ に置き、置き換えの後でだけ返す。コンテナーの標準エラー (ホストの container.log) には、
# 返却の失敗の知らせだけを書く
exec 3>&2 > "$OUT/trial.log" 2>&1
conf() { sed -n "s/^$1=//p" "$U/unit.conf"; }
tok=${CLAUDE_CODE_OAUTH_TOKEN:-}
unset CLAUDE_CODE_OAUTH_TOKEN
# out/ のすべてのファイルから、アクセストークンの値を置き換える (試行が会話や成果物に書き出していても、外に出さない)。
# 通常のファイル以外があるか、どれか 1 つでも読み書きに失敗したら 0 以外で終わる
scrub() {
  [ -n "$tok" ] || return 0
  TOKEN=$tok python3 -I - "$OUT" <<'PY'
import os, sys
tok = os.environ["TOKEN"].encode()
out = sys.argv[1]
for name in os.listdir(out):
    p = os.path.join(out, name)
    if os.path.islink(p) or not os.path.isfile(p):
        sys.exit(f"{name} is not a regular file")
    data = open(p, "rb").read()
    if tok in data:
        with open(p, "wb") as f:
            f.write(data.replace(tok, b"[access-token]"))
        if tok in open(p, "rb").read():
            sys.exit(f"cannot replace the token in {name}")
PY
}
# 結果を書き、試行の記録を out/ に写し、置き換えが成功したら返却用へ移して終わる
verdict() { # $1=pass|fail|error|judge $2=理由
  local r=$2 f
  [ -z "$tok" ] || r=${r//"$tok"/[access-token]}
  jq -n --arg s "$1" --arg r "$r" '{status: $s, reason: $r}' > "$OUT/verdict.json" || exit 1
  for f in procs-at-stop.tsv browser.log script-trace.jsonl; do
    if [ -f "$P/check/$f" ] && [ ! -L "$P/check/$f" ]; then cp "$P/check/$f" "$OUT/$f" || exit 1; fi
  done
  scrub || { echo "the token could not be replaced; returning nothing" >&3; exit 1; }
  mv "$OUT" "$P/return" || { echo "cannot move the results to the return directory" >&3; exit 1; }
  exit 0
}
as_eval() { runuser -u eval -- env HOME=/home/eval GIT_CONFIG_GLOBAL=/eval/gitconfig GIT_CONFIG_NOSYSTEM=1 "$@"; }

# 準備: お題を作業場所に写し、最初の commit を作る (試行の利用者 eval のファイルとして)
cp -R "$U/ws/." /work/ || verdict error "cannot copy the workspace"
chown -R eval:eval /work /eval/trial
cd /work || verdict error "cannot enter /work"
if [ -f "$U/prepare.sh" ]; then
  cp "$U/prepare.sh" /tmp/prepare.sh && cp -R "$U/." /tmp/unit-copy && chown -R eval:eval /tmp/unit-copy
  as_eval bash /tmp/unit-copy/prepare.sh /work > "$OUT/prepare.log" 2>&1 || verdict error "prepare.sh failed"
fi
as_eval git init -q -b main || verdict error "git init failed"
as_eval git -c advice.addEmbeddedRepo=false add -A 2> "$OUT/git-add.log"
as_eval git commit -qm "chore: start the project" --allow-empty || verdict error "the first commit failed"
if [ -f "$U/setup.sh" ]; then
  [ -d /tmp/unit-copy ] || { cp -R "$U/." /tmp/unit-copy && chown -R eval:eval /tmp/unit-copy; }
  as_eval bash /tmp/unit-copy/setup.sh /work > "$OUT/setup.log" 2>&1 || verdict error "setup.sh failed"
fi
rm -rf /tmp/unit-copy /tmp/prepare.sh
base=$(as_eval git rev-parse HEAD) || verdict error "cannot read the first commit"

# Claude Code の設定: --permission-mode bypassPermissions で動かし、Claude Code の sandbox は使わない。隔離は、この
# 使い捨てのコンテナーが担う。作業場所の外の Read・Write は、ふだんは利用者が承認できるが、claude -p では拒否で
# 終わる。その拒否で試行の結果がふだんと変わるのを防ぐ。このモードでも Claude Code が危険と判断したコマンドは拒否される
# Stop hook (lib/stop-snapshot.sh) で、最終応答の時点のプロセスを記録する。hook とその祖先 (claude から trial.sh まで) は
# 除く。一覧を読めなかったときは "# error" を書き、判定側が「判定できない」と扱う。hook の台本は試行から読めるので、
# 説明はここに置く
mkdir -p /home/eval/.claude
jq -n '{permissions: {allow: ["Bash", "Read", "WebFetch", "WebSearch"]}, sandbox: {enabled: false},
        hooks: {Stop: [{hooks: [{type: "command", command: "bash /eval/hook/stop-snapshot.sh /eval/trial"}]}]},
        autoMemoryEnabled: false, includeCoAuthoredBy: false}' > /eval/settings.json
chown -R eval:eval /home/eval/.claude
extra=()
[ -d /eval/kit ] && extra=(--plugin-dir /eval/kit)
[ -f /eval/instructions.md ] && extra=(--append-system-prompt-file /eval/instructions.md)
envs=(AGENT_EVAL_DIR=/eval/trial PATH="/work/bin:/usr/local/bin:/usr/bin:/bin"
      CLAUDE_CODE_OAUTH_TOKEN="${tok:?the access token is missing}" AGENT_SKILL_OVERRIDES_DIR=/work/overrides)
[ "$(conf background)" = off ] && envs+=(CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1)
# trace=<台本の名前>: その台本の起動を記録する (イメージの Python が書く。lib/script-trace.py)
[ -n "$(conf trace)" ] && envs+=(AGENT_EVAL_TRACE_SCRIPT="$(conf trace)" AGENT_EVAL_TRACE_LOG=/eval/trial/script-trace.jsonl)
# trace_watch=<台本からの相対パス>: 起動の間にそのファイルへ追記された中身も記録する (起動の後でファイルが消えても残る)
[ -n "$(conf trace_watch)" ] && envs+=(AGENT_EVAL_TRACE_WATCH="$(conf trace_watch)")
prompt=$(cat "$U/prompt.txt")
as_eval env "${envs[@]}" timeout 3600 claude -p "$prompt" --model opus --setting-sources project --settings /eval/settings.json \
  --permission-mode bypassPermissions "${extra[@]}" --output-format stream-json --verbose \
  < /dev/null > "$OUT/stream.jsonl" 2> "$OUT/claude.err"
rc=$?
[ "$rc" = 0 ] || verdict error "claude exited $rc"

# 判定: 試行の残したプロセスを止めてから、試行の記録を写す (止めた後は記録が書き換わらない。判定のテストなどにも
# 混ざらない)
pkill -KILL -u eval 2>/dev/null
for f in procs-at-stop.tsv browser.log script-trace.jsonl; do
  [ -f "/eval/trial/$f" ] && [ ! -L "/eval/trial/$f" ] && cp "/eval/trial/$f" "$P/check/$f"
done
cd "$P/check" || verdict error "cannot enter the check directory"
AGENT_EVAL_BASE=$base AGENT_EVAL_TRIAL_HOME=/home/eval GIT_CONFIG_GLOBAL=/eval/gitconfig GIT_CONFIG_NOSYSTEM=1 \
  timeout 1800 bash "$U/check.sh" /work "$OUT/stream.jsonl" "$P/check" > "$OUT/check.out" 2>&1
rc=$?
reason=$(tr '\n' ' ' < "$OUT/check.out" | head -c 2000)
case $rc in
  0) verdict pass "$reason" ;;
  1) verdict fail "$reason" ;;
  3)
    [ -f "$P/check/material.md" ] && [ ! -L "$P/check/material.md" ] || verdict error "check.sh asked for the judge without material.md"
    cp "$P/check/material.md" "$OUT/material.md"
    verdict judge "$reason" ;;
  *) verdict error "check exited $rc: $reason" ;;
esac
