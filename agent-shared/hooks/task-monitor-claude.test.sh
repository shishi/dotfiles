#!/usr/bin/env bash
# Claude Code の監視 hook を、偽の Stop 入力と判定役の代役で確かめる。
set -eu

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
HOOK="$HOOK_DIR/task-monitor.sh"
HELPERS="$HOOK_DIR/../../claude/hooks/lib"
work=$(mktemp -d "${TMPDIR:-/tmp}/task-monitor claude.XXXXXX")
trap 'rm -rf "$work"' EXIT
export TASK_MONITOR_STATE_DIR="$work/state" TASK_MONITOR_TASKS_DIR="$work/tasks" TASK_MONITOR_MINUTE=0
export TASK_MONITOR_JUDGE="$work/judge.sh"
# 起こさない退行では監視が回り続けるので、時間で切る。macOS には timeout が無いため、repo の代替を使う
TIMEOUT="$HOOK_DIR/../../tests/agent-evals/lib/timeout.sh"
mkdir -p "$work/tasks"

fail() { echo "not ok: $1" >&2; exit 1; }
ok() { echo "ok: $1"; }
has() { grep -qF -- "$2" <<<"$1" || fail "$3: '$2' が無い: $1"; }

# 判定役の代役: 入力を judge.in に追記し、answers の先頭行の判定を返して消費する。answers が fail なら失敗する。
cat > "$work/judge.sh" <<'J'
w=$(dirname "$0")
cat >> "$w/judge.in"; echo "---" >> "$w/judge.in"
a=$(head -n 1 "$w/answers"); tail -n +2 "$w/answers" > "$w/answers.new"; mv "$w/answers.new" "$w/answers"
[ "$a" = fail ] && exit 1
if [ "$a" = progressing-rc1 ]; then jq -cn '{type:"result",subtype:"success",is_error:false,structured_output:{status:"progressing",reason:"x"}}'; exit 1; fi
if [ "$a" = noreason ]; then jq -cn '{type:"result",subtype:"success",is_error:false,structured_output:{status:"progressing"}}'; exit 0; fi
jq -cn --arg s "$a" '{type:"result",subtype:"success",is_error:false,structured_output:{status:$s,reason:"代役の判定"}}'
J
answers() { printf '%s\n' "$@" > "$work/answers"; : > "$work/judge.in"; }
stop() { jq -cn --arg sid "${2:-s1}" --argjson t "$1" '{session_id:$sid, cwd:"/tmp", hook_event_name:"Stop", background_tasks:$t}'; }
SHELL_TASK='[{"id":"b1","type":"shell","status":"running","description":"依存の取得","command":"bash deps.sh"}]'
printf '{"level":"warn","payload":{"msg":"Retrying (1/inf)..."}}\n' > "$work/tasks/b1.output"

set +e
out=$(stop '[]' | bash "$HOOK" claude 2>&1); rc=$?
set -e
[ $rc = 0 ] && [ -z "$out" ] || fail "タスクなし: rc=$rc out=$out"
ok "実行中のタスクが無ければ何もしない"

answers progressing progressing stalled
set +e
out=$(stop "$SHELL_TASK" | bash "$HOOK" claude 2>&1 >/dev/null); rc=$?
set -e
[ $rc = 2 ] || fail "停滞: rc=$rc"
has "$out" "b1" "停滞の起床文"; has "$out" "stalled" "停滞の起床文"; has "$out" "TaskStop で止め" "停滞の起床文"
has "$out" "Retrying (1/inf)" "停滞の起床文"
[ "$(grep -c '^---$' "$work/judge.in")" = 3 ] || fail "判定は 3 回のはず"
has "$(cat "$work/judge.in")" "(first check)" "1 回目の判定入力"
has "$(cat "$work/judge.in")" "bash deps.sh" "判定入力のコマンド"
has "$(cat "$work/judge.in")" "CURRENT ACTIVITY:" "判定入力の動作状況"
has "$out" "動作状況:" "停滞の起床文の動作状況"
ok "進んでいる間は起こさず、停滞したら動作状況を添えて起こす"

answers fail
set +e
out=$(stop "$SHELL_TASK" | bash "$HOOK" claude 2>&1 >/dev/null); rc=$?
set -e
[ $rc = 2 ] || fail "判定役の失敗: rc=$rc"; has "$out" "unclear" "判定役の失敗"
for a in progressing-rc1 noreason; do
  answers $a
  set +e
  out=$(stop "$SHELL_TASK" | bash "$HOOK" claude 2>&1 >/dev/null); rc=$?
  set -e
  [ $rc = 2 ] || fail "$a: rc=$rc"; has "$out" "unclear" "$a"
done
ok "判定役が失敗したら、出力の形が正しく見えても unclear として起こす"

printf '%s\n' '{"type":"assistant","sessionId":"x","message":{"content":[{"type":"tool_use","name":"Grep","input":{"pattern":"onFailure"}}]}}' > "$work/sub.jsonl"
ln -s "$work/sub.jsonl" "$work/tasks/a1.output"
answers stalled
set +e
stop '[{"id":"a1","type":"subagent","status":"running","description":"レビュー","agent_type":"correctness-reviewer"},{"id":"m1","type":"monitor","status":"running","description":"x"}]' | bash "$HOOK" claude >/dev/null 2>&1; rc=$?
set -e
[ $rc = 2 ] || fail "子エージェント: rc=$rc"
has "$(cat "$work/judge.in")" "[tool] Grep" "子エージェントの判定入力"
[ "$(grep -c '^---$' "$work/judge.in")" = 1 ] || fail "monitor のタスクは判定しない"
ok "子エージェントは会話記録の抜粋で判定し、ほかの種類は見ない"

# Windows の Claude Code は、子の出力ファイルを会話記録へのリンクでなく空のファイルにする
mkdir -p "$work/sproj/s6/subagents"
cp "$work/sub.jsonl" "$work/sproj/s6/subagents/agent-a2.jsonl"; : > "$work/tasks/a2.output"
answers progressing stalled
set +e
out=$(jq -cn --arg p "$work/sproj/s6.jsonl" '{session_id:"s6", cwd:"/tmp", hook_event_name:"Stop", transcript_path:$p,
    background_tasks:[{id:"a2",type:"subagent",status:"running",description:"調査",agent_type:"Explore"}]}' |
  bash "$HOOK" claude 2>&1 >/dev/null); rc=$?
set -e
[ $rc = 2 ] || fail "空の出力ファイルの子: rc=$rc out=$out"
has "$(cat "$work/judge.in")" "[tool] Grep" "空の出力ファイルの子の判定入力"
case $out in *base64:*) fail "タスクの一覧を読めていない: $out" ;; esac
ok "子の出力ファイルが空なら、会話記録を読んで判定する"

answers progressing progressing progressing
set +e
s=$(date +%s)
out=$(stop "$SHELL_TASK" | TASK_MONITOR_MINUTE=1 TASK_MONITOR_BUDGET_MIN=15 bash "$HOOK" claude 2>&1 >/dev/null); rc=$?
e=$(( $(date +%s) - s ))
set -e
[ $rc = 2 ] || fail "上限: rc=$rc"; has "$out" "b1" "上限の起床文"; has "$out" "progressing" "上限の起床文"
# 2 回目の確認は 10 + 20 秒後。外部コマンドの起動が遅い Git Bash では 1 回の確認に 3 秒ほどかかるため、上限を 19 秒にする
[ "$e" -ge 9 ] && [ "$e" -le 19 ] || fail "上限: 1 回確認した直後に起こすはず (経過 ${e}s)"
ok "hook の制限時間が尽きる前に状態を添えて起こす"

answers progressing progressing progressing progressing
stop "$SHELL_TASK" s2 | TASK_MONITOR_MINUTE=1 bash "$HOOK" claude > "$work/first.out" 2>&1 &
first=$!
sleep 2
stop '[]' s2 | bash "$HOOK" claude
for _ in 1 2 3 4; do kill -0 $first 2>/dev/null || break; sleep 1; done
kill -0 $first 2>/dev/null && fail "古い監視が 1 分 (代役では 1 秒) 以内に終わらない"
set +e; wait $first; rc=$?; set -e
[ $rc = 0 ] && [ ! -s "$work/first.out" ] || fail "古い監視: rc=$rc out=$(cat "$work/first.out")"
ok "新しい Stop が来たら古い監視は黙って終わる"

# 1 つの指示で動き続ける担当。TASK_MONITOR_MINUTE=1 では 1 分を 1 秒として、120 秒を超えたら起こす。
# 記録の時刻は T0 からの秒で書く: long_mate <名前> <行...>
lproj="$work/lproj"; mkdir -p "$lproj/s4/subagents"
T0=$(date +%s)
at() { jq -nr --argjson t $((T0 + $1)) '$t | todate'; }
long_mate() {
  local name=$1; shift
  jq -cn --arg n "$name" '{name:$n, taskKind:"in_process_teammate"}' > "$lproj/s4/subagents/agent-a$name.meta.json"
  printf '%s\n' "$@" > "$lproj/s4/subagents/agent-a$name.jsonl"
}
instr() { jq -cn --arg ts "$(at "$1")" '{type:"user", timestamp:$ts, message:{content:"<teammate-message teammate_id=\"team-lead\">\n測って</teammate-message>"}}'; }
call() { jq -cn --arg ts "$(at "$1")" '{type:"assistant", timestamp:$ts, message:{content:[{type:"tool_use",name:"Bash",input:{}}]}}'; }
result() { jq -cn --arg ts "$(at "$1")" '{type:"user", timestamp:$ts, message:{content:[{type:"tool_result",content:"x"}]}}'; }
compacted() { jq -cn --arg ts "$(at "$1")" '{type:"user", timestamp:$ts, isCompactSummary:true, message:{content:"This session is being continued"}}'; }
# 文だけの発言: said <時刻> [stop_reason]。end_turn はターンの終わり、tool_use は続けて道具を呼ぶ途中
said() { jq -cn --arg ts "$(at "$1")" --arg sr "${2:-}" '{type:"assistant", timestamp:$ts, message:({content:[{type:"text",text:"終わりました"}]} + if $sr == "" then {} else {stop_reason:$sr} end)}'; }
# ターンの途中に入る注記 (本文は文字列で isMeta が付く)
noted() { jq -cn --arg ts "$(at "$1")" '{type:"user", timestamp:$ts, isMeta:true, message:{content:"Output token limit hit. Resume"}}'; }
# ターンを終えた後に追記される、背景の作業の知らせ
pinged() { jq -cn --arg ts "$(at "$1")" '{type:"attachment", timestamp:$ts, attachment:{type:"queued_command", origin:{kind:"task-notification"}, prompt:"<task-notification>"}}'; }
stop_long() { jq -cn --arg p "$lproj/s4.jsonl" '{session_id:"s4", cwd:"/tmp", hook_event_name:"Stop", transcript_path:$p, background_tasks:[]}'; }
run_long() { set +e; out=$(stop_long | TASK_MONITOR_MINUTE=1 TASK_MONITOR_BUDGET_MIN=15 bash "$TIMEOUT" 60 bash "$HOOK" claude stop "$HELPERS" 2>&1 >/dev/null); rc=$?; set -e; }

# 要約で会話が続いた記録・注記・道具の結果は、新しい指示として数えない。
# 待ち時間を短くするため、始まりを 190 秒前にして、次の確かめまでは 240 秒に届かないようにする
long_mate measure "$(instr -190)" "$(call -189)" "$(result -100)" "$(compacted -60)" "$(noted -50)" "$(call -2)"
# 文を出して、続けて道具を呼ぶ途中の担当
long_mate talking "$(instr -400)" "$(call -300)" "$(said -1 tool_use)"
# 出力の上限で文が切れた担当は、自動で続きを書く
long_mate cutoff "$(instr -400)" "$(call -300)" "$(said -1 max_tokens)"
run_long
[ $rc = 2 ] || fail "動き続ける担当: rc=$rc out=$out"
has "$out" "talking" "文を出して道具へ進む途中の担当"
has "$out" "cutoff" "出力の上限で文が切れた担当"
has "$out" "measure" "動き続ける担当の起床文"; has "$out" "TaskStop" "動き続ける担当の起床文"; has "$out" "指示が届きません" "動き続ける担当の起床文"
ok "1 つの指示で 120 分を超えて動き続ける担当がいれば、文を出して道具へ進む途中でも、実行中のタスクが無くても起こす"

long_mate short "$(instr -60)" "$(call -2)"
long_mate finished "$(instr -400)" "$(call -300)" "$(said -290)"
# ターンを終えた後に知らせが追記され、記録のファイルだけが新しくなった担当
long_mate pinged "$(instr -400)" "$(call -300)" "$(said -290)" "$(pinged -1)"
long_mate renewed "$(instr -400)" "$(call -300)" "$(instr -30)" "$(call -2)"
# TaskStop で止めた担当の記録は道具の呼び出しで終わり、その後は増えない
long_mate killed "$(instr -400)" "$(call -300)"
# 最後の発言が 40 分前 (道具へ進む途中) で止まり、その後に別の種類の記録が追記された担当
long_mate stale "$(instr -400)" "$(said -40 tool_use)" "$(pinged -1)"
# 長く動いて、いま最終応答を返したばかりの担当。監視は 10 秒待ってから確かめるので、先の時刻で書く
long_mate justdone "$(instr -400)" "$(call -300)" "$(said 8 end_turn)"
run_long
[ $rc = 0 ] && [ -z "$out" ] || fail "起こさない担当: rc=$rc out=$out"
ok "同じ段階では 2 度起こさず、120 分未満・ターンを終えた (直後を含む)・新しい指示を受けた・止めた担当は起こさない"

# 240 分 (ここでは 240 秒) を超えたら、もう一度起こす
while [ $(date +%s) -lt $((T0 + 42)) ]; do sleep 1; done
long_mate short "$(instr 38)" "$(call 41)"
long_mate renewed "$(instr 38)" "$(call 41)"
# measure は動き続けているので、記録も増えている
long_mate measure "$(instr -190)" "$(call -189)" "$(result -100)" "$(compacted -60)" "$(noted -50)" "$(call -2)" "$(result 40)" "$(call 41)"
run_long
[ $rc = 2 ] || fail "240 分を超えた担当: rc=$rc out=$out"
has "$out" "measure" "240 分の起床文"
case $out in *short*|*finished*|*pinged*|*renewed*|*killed*|*stale*|*justdone*|*talking*|*cutoff*) fail "240 分の起床文にほかの担当が入っている: $out" ;; esac
ok "240 分を超えたら同じ担当をもう一度起こす"

# 担当の確かめは、出力ファイルに書くプロセスが残っていないことを /proc で見る。見られない OS では働かない
[ -d /proc/self/fd ] || { ok "(/proc の無い OS なので、チームの担当の確かめは試さない)"; exit 0; }

# チームの担当の会話記録を作る: teammate <名前> <種類> <会話記録の行...>
proj="$work/proj"; mkdir -p "$proj/s3/subagents"
teammate() {
  local name=$1 kind=$2; shift 2
  jq -cn --arg n "$name" --arg k "$kind" '{name:$n, taskKind:$k}' > "$proj/s3/subagents/agent-a$name.meta.json"
  printf '%s\n' "$@" > "$proj/s3/subagents/agent-a$name.jsonl"
}
stop_team() { jq -cn --arg p "$proj/s3.jsonl" '{session_id:"s3", cwd:"/tmp", hook_event_name:"Stop", transcript_path:$p, background_tasks:[]}'; }
# 背景の作業を始めた記録。出力ファイルも作る: started <ID>
started() { echo done > "$work/tasks/$1.output"; jq -cn --arg i "$1" --arg o "$work/tasks/$1.output" '{type:"user", timestamp:"2026-01-01T00:00:00.000Z", toolUseResult:{backgroundTaskId:$i, backgroundOutputPath:$o}, message:{content:[{type:"tool_result",content:"x"}]}}'; }
ended() { jq -cn --arg ts "${1:-2026-01-01T00:00:01.000Z}" '{type:"assistant", timestamp:$ts, message:{content:[{type:"text",text:"知らせを待ちます"}]}}'; }
CALLING='{"type":"assistant","timestamp":"2026-01-01T00:00:02.000Z","message":{"content":[{"type":"tool_use","name":"Bash","input":{}}]}}'
notified() { jq -cn --arg i "$1" '{type:"attachment", timestamp:"2026-01-01T00:00:03.000Z", attachment:{type:"queued_command", origin:{kind:"task-notification"}, prompt:("<task-notification>\n<task-id>" + $i + "</task-id>")}}'; }

teammate integrate in_process_teammate "$(started t1)" "$(ended)"
set +e
out=$(stop_team | bash "$TIMEOUT" 60 bash "$HOOK" claude stop "$HELPERS" 2>&1 >/dev/null); rc=$?
set -e
[ $rc = 2 ] || fail "終わった作業を待つ担当: rc=$rc out=$out"
has "$out" "integrate" "担当の起床文"; has "$out" "SendMessage" "担当の起床文"; has "$out" "t1" "担当の起床文"

jq -cn '{name:"nopath", taskKind:"in_process_teammate"}' > "$proj/s3/subagents/agent-anopath.meta.json"
echo done > "$work/tasks/t7.output"
{ jq -cn '{type:"user", timestamp:"2026-01-01T00:00:00.000Z", toolUseResult:{backgroundTaskId:"t7"}, message:{content:[]}}'; ended; } > "$proj/s3/subagents/agent-anopath.jsonl"
set +e
out=$(stop_team | bash "$TIMEOUT" 60 bash "$HOOK" claude stop "$HELPERS" 2>&1 >/dev/null); rc=$?
set -e
[ $rc = 2 ] || fail "出力の場所が記録に無い作業: rc=$rc out=$out"; has "$out" "t7" "出力の場所が無い作業"
ok "担当が待っている背景の作業が終わっていれば、実行中のタスクが無くても起こす"

teammate got in_process_teammate "$(started t2)" "$(ended)" "$(notified t2)"
teammate working in_process_teammate "$(started t3)" "$(ended)" "$CALLING"
teammate child subagent "$(started t4)" "$(ended)"
teammate knew in_process_teammate "$(started t5)" "$(ended 2099-01-01T00:00:00.000Z)"
teammate running in_process_teammate "$(started t6)" "$(ended)"
sleep 30 > "$work/tasks/t6.output" &
alive=$!
set +e
out=$(stop_team | TASK_MONITOR_MINUTE=1 TASK_MONITOR_BUDGET_MIN=15 bash "$HOOK" claude stop "$HELPERS" 2>&1); rc=$?
set -e
kill $alive 2>/dev/null || :
[ $rc = 0 ] && [ -z "$out" ] || fail "起こさない担当: rc=$rc out=$out"
ok "同じ作業では 2 度起こさず、知らせを受けた・動いている・先に終わったと知っている・作業がまだ動いている担当と、チーム以外の子は起こさない"

# 走査の途中で新しい Stop が来たら、知らせも印も残さない。印だけが残ると、新しい監視がその知らせを飛ばす。
# 2 人の担当に終わった作業を待たせ、2 人目の会話記録が初めて読まれる時 (1 人目の知らせを見つけた後) に
# 世代を書き換える。読まれた時は jq の代役で知る (Windows の jq は Git Bash の FIFO を開けない)
rproj="$work/rproj"; mkdir -p "$rproj/s5/subagents" "$work/state/claude/s5" "$work/racebin"
T0=$(date +%s)
for n in racer1 racer2; do
  jq -cn --arg n "$n" '{name:$n, taskKind:"in_process_teammate"}' > "$rproj/s5/subagents/agent-a$n.meta.json"
  printf '%s\n' "$(started "t-$n")" "$(said 0)" > "$rproj/s5/subagents/agent-a$n.jsonl"
done
cat > "$work/racebin/jq" <<'J'
#!/usr/bin/env bash
for last; do :; done
case $last in
  */agent-aracer?.jsonl)
    if [ ! -e "$RACE_SEEN" ]; then printf '%s\n' "$last" > "$RACE_SEEN"
    elif [ "$(cat "$RACE_SEEN")" != "$last" ]; then echo other > "$RACE_GEN"; fi ;;
esac
exec "$RACE_JQ" "$@"
J
chmod +x "$work/racebin/jq"
set +e
out=$(jq -cn --arg p "$rproj/s5.jsonl" '{session_id:"s5", cwd:"/tmp", hook_event_name:"Stop", transcript_path:$p, background_tasks:[]}' |
  RACE_JQ="$(command -v jq)" RACE_SEEN="$work/racer.seen" RACE_GEN="$work/state/claude/s5/gen" PATH="$work/racebin:$PATH" \
  TASK_MONITOR_MINUTE=1 TASK_MONITOR_BUDGET_MIN=15 bash "$TIMEOUT" 60 bash "$HOOK" claude stop "$HELPERS" 2>&1 >/dev/null); rc=$?
set -e
[ "$(cat "$work/state/claude/s5/gen")" = other ] || fail "走査中の新しい Stop: 2 人目の記録が読まれていない"
[ $rc = 0 ] && [ -z "$out" ] || fail "走査中の新しい Stop: rc=$rc out=$out"
marks=$(ls "$work/state/claude/s5" | grep '^woke-' || :)
[ -z "$marks" ] || fail "走査中に新しい Stop が来たのに印が残っている: $marks"
ok "走査の途中で新しい Stop が来たら、知らせも印も残さない"
