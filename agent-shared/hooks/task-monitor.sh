#!/usr/bin/env bash
set -u
HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)" || exit 1
. "$HOOK_DIR/lib/task-monitor-common.sh" || exit 1
agent=${1:-}
mode=${2:-stop}
helper_dir=${3:-}
case $agent:$mode in claude:*|codex:*|agy:pending|opencode:pending) ;; *) exit 1 ;; esac
in=$(cat)
sid=$(jq -j '.session_id // empty' <<<"$in")
state=$(tm_state_dir "$agent" "$sid") || exit 0

pending_change() {
  local recorder="$HOOK_DIR/../kata/scripts/kata-record.py" pending py_bin
  [ -r "$recorder" ] || return 0
  [ -z "$(jq -r '.agent_id // empty' <<<"$in")" ] || return 0
  if ! py_bin=$(command -v python3 || command -v python) ||
      ! pending=$("$py_bin" -B "$recorder" --playbook kata --pending "$sid"); then
    pending='検証記録を読み取れません。記録処理と保存先を確認してください。'
  fi
  [ -n "$pending" ] || return 0
  if jq -es 'all(.status == "blocked" or .status == "cancelled")' <<<"$pending" >/dev/null 2>&1; then
    if [ -f "$state/recheck" ] && [ "$(cat "$state/recheck")" = "$pending" ]; then
      return 0
    fi
    printf '%s\n' "$pending" > "$state/recheck"
    printf '中止または保留の根拠が確認できません。本人の指示や承認待ちを確認し、進められる場合は running に戻して続けてください。返答が必要なら未達を明示して本人に尋ねてください。\n'
  fi
  printf '実装の検証が残っています。元の依頼と次の項目を照合し、実際の操作と結果を確認してください。確認後に kata-record.py で同じ run_id の判定を更新してください。本人の中止指示と実際の進行不能は未達のまま理由と根拠を記録してください。\n%s\n' "$pending"
}

if [ "$mode" = pending ]; then
  pending_change
  exit $?
fi

finish_claude() {
  local pending
  pending=$(pending_change) || exit 1
  [ -n "$pending" ] || exit 0
  printf '%s\n' "$pending" >&2
  exit 2
}

# Claude の Stop は実行中の一覧を渡し、asyncRewake が終了コード 2 で会話を再開します。
monitor_claude() {
  cwd=$(jq -r '.cwd // empty' <<<"$in")

  # 新しいターン終了で数え直す。後から来た Stop が世代を書き換え、古い監視は次の 1 分の区切りで終わる。
  gen=$$
  printf '%s\n' "$gen" > "$state/gen"

  tasks=$(jq -c '[.background_tasks[]? | select(.type == "shell" or .type == "subagent")]' <<<"$in")

  # チームの担当は、背景の作業の終わりを待ってターンを終えると、終わりの知らせが届いても動き出さないことがある。
  # ターンを終えた担当は実行中の一覧に載らないので、この 1 日に動いた担当の会話記録を直接見る。
  transcript=$(jq -r '.transcript_path // empty' <<<"$in")
  team_dir=${transcript%.jsonl}/subagents
  teammates() {
    [ -n "$transcript" ] && [ -d "$team_dir" ] || return 0
    local t
    find "$team_dir" -maxdepth 1 -name '*.jsonl' -mmin -1440 2>/dev/null | while IFS= read -r t; do
      [ "$(jq -r '.taskKind // empty' "${t%.jsonl}.meta.json" 2>/dev/null)" = in_process_teammate ] && printf '%s\n' "$t"
    done
    return 0
  }
  # 担当がターンを終えていれば、始めたのに終わりの知らせをまだ受け取っていない背景の作業を
  # 「ID、出力ファイル、ターンを終えた時刻」で返す。最後の発言が道具の呼び出しなら実行中なので返さない。
  awaited_tasks() {
    jq -R -n -r '
      reduce (inputs | fromjson?) as $r ({started: {}, notified: {}, turn: null};
        if $r.type == "assistant" or $r.type == "user" then
          .turn = $r
          | if ($r.toolUseResult | type) == "object" and $r.toolUseResult.backgroundTaskId != null
            then .started[$r.toolUseResult.backgroundTaskId | tostring] = ($r.toolUseResult.backgroundOutputPath // "") else . end
        elif $r.type == "attachment" and $r.attachment.origin.kind == "task-notification" then
          (($r.attachment.prompt // "" | capture("<task-id>(?<i>[^<]+)</task-id>").i)? // null) as $i
          | if $i then .notified[$i] = true else . end
        else . end)
      | select(.turn != null and .turn.type == "assistant"
          and (.turn.message.content | if type == "array" then any(.[]; .type == "tool_use") else false end | not))
      | (.turn.timestamp | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601) as $end
      | .notified as $n | .started | to_entries[] | select($n[.key] | not) | [.key, (.value | if . == "" then "-" else . end), $end] | @tsv' "$1" 2>/dev/null
  }
  # いまのターンを始めた指示の時刻、ターンの状態、最後の発言の時刻を返す。状態は、ターンを終えていれば 0、
  # 道具の呼び出し中・結果待ち・続けて道具を呼ぶ途中なら 1。発言の記録は内容の区切りごとに分かれ、どれにもその応答の
  # stop_reason が入る (ターンの終わりは end_turn。出力の上限で切れた max_tokens は自動で続きを書くので途中)。
  # stop_reason の無い記録は、最後が文だけなら終えたとみなす。ターンを終えた後にも知らせ (attachment) が追記されるので、
  # 動いているかはファイルの更新時刻でなく最後の発言の時刻で見る。時刻が読めなければ空を返す。
  # 司令塔からの SendMessage や最初の依頼は、本文が文字列の user のレコードとして入る。道具の結果・注記 (isMeta)・
  # 要約で会話を続けた記録は同じターンの続きなので数えない。指示が無ければ何も返さない。
  turn_start() {
    jq -R -n -r '
      reduce (inputs | fromjson?) as $r ({start: null, turn: null};
        if $r.type == "assistant" or $r.type == "user" then
          .turn = $r
          | if $r.type == "user" and ($r.isMeta | not) and ($r.isCompactSummary | not) and ($r.message.content | type) == "string"
            then .start = $r.timestamp else . end
        else . end)
      | select(.start != null)
      | [(.start | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601),
         (if .turn.type != "assistant" then 1
          elif .turn.message.stop_reason == "end_turn" then 0
          elif .turn.message.stop_reason != null then 1
          elif .turn.message.content | if type == "array" then any(.[]; .type == "tool_use") else false end then 1
          else 0 end),
         ((.turn.timestamp | sub("\\.[0-9]+Z$"; "Z") | fromdateiso8601)? // "")] | @tsv' "$1" 2>/dev/null
  }
  # 担当は 1 ターンの間、送った指示を受け取らない。方式の悪い作業を何時間も続けても誰も止められないので、
  # 1 つの指示で長く動き続ける担当を、知らせの候補 (long と marks) に足す。実測では担当の 1 ターンは
  # 中央値 2 分、95% が 52 分以内で、120 分以上は 0.6% だった。120 分で知らせ、その後は 240 分、480 分…で知らせ直す。
  check_long_turn() {
    local t=$1 start calling last now limit stage key name unit=$TASK_MONITOR_MINUTE
    [ "$unit" -gt 0 ] || unit=1
    IFS=$'\t' read -r start calling last <<<"$(turn_start "$t")"
    [ -n "$start" ] && [ "$calling" = 1 ] || return 0
    now=$(date +%s)
    [ -n "$last" ] || last=$(stat -c %Y "$t" 2>/dev/null || stat -f %m "$t" 2>/dev/null) || return 0
    # TaskStop で止めた担当の記録は道具の呼び出しで終わるので、30 分発言が無ければ止まったとみなす。
    # 1 回の道具の呼び出しで 30 分を超える担当は見落とす (Bash の 1 回の上限は 10 分)
    [ $((now - last)) -lt $((30 * unit)) ] || return 0
    limit=$((120 * unit)) stage=0
    [ $((now - start)) -ge $limit ] || return 0
    while [ $((now - start)) -ge $((limit * 2)) ]; do limit=$((limit * 2)) stage=$((stage + 1)); done
    key="$state/woke-turn-$(basename "$t" .jsonl)-$start-$stage"
    [ -e "$key" ] && return 0
    marks="$marks$key"$'\n'
    name=$(jq -r '.name // empty' "${t%.jsonl}.meta.json" 2>/dev/null)
    long="$long- 担当 ${name:-?}: 1 つの指示で $(( (now - start) / unit )) 分動き続けています (会話記録 $t)"$'\n'
  }
  check_teammates() {
    # 走査中は印と文を集めるだけにする。途中で新しい Stop が来た時に印だけが残ると、新しい監視がその知らせを飛ばす
    local t id out ended mtime now name woke= long= marks= k
    while IFS= read -r t; do
      [ -n "$t" ] || continue
      while IFS=$'\t' read -r id out ended; do
        [[ $id =~ ^[A-Za-z0-9._-]+$ ]] || continue
        [ "$out" != - ] || out="$tasks_dir/$id.output"
        [ -e "$state/woke-task-$id" ] && continue
        mtime=$(stat -c %Y "$out" 2>/dev/null || stat -f %m "$out" 2>/dev/null) || continue
        now=$(date +%s)
        # 担当がターンを終える 2 分前より後に終わった作業だけを見る。それより前に終わった作業は、担当が知ったうえで
        # 手を止めている。最後の応答を作っている間に終わった作業は、知らせがそのターンに間に合わないので含める。
        # Claude Code は作業が終わると出力ファイルの末尾に終了コードの行を書くので、更新時刻を終わった時刻として使う。
        # 終わった直後は知らせで担当が動き出すことがあるので 5 分待つ。
        [ "$mtime" -ge $((ended - 120)) ] && [ $((now - mtime)) -ge $((5 * TASK_MONITOR_MINUTE)) ] || continue
        tm_activity "$out" "$helper_dir" | grep -q '^processes: none' || continue
        marks="$marks$state/woke-task-$id"$'\n'
        name=$(jq -r '.name // empty' "${t%.jsonl}.meta.json" 2>/dev/null)
        woke="$woke- 担当 ${name:-?}: 背景の作業 $id は $(( (now - mtime) / 60 )) 分前に終わっています (出力 $out)"$'\n'
      done <<<"$(awaited_tasks "$t")"
      check_long_turn "$t"
    done <<<"$(teammates)"
    [ -n "$woke" ] || [ -n "$long" ] || return 0
    # 読んでいる間に新しい Stop が来ていたら、新しい監視に任せる
    superseded && exit 0
    while IFS= read -r k; do [ -z "$k" ] || : > "$k"; done <<<"$marks"
    [ -z "$woke" ] || printf '監視: チームの担当が始めた背景の作業が、担当がターンを終えた後に終わりましたが、担当は終わりの知らせを受け取っていません。出力を確かめ、担当がその結果を待っていたなら SendMessage で結果を伝えて続きを促して。\n%s' "$woke" >&2
    [ -z "$long" ] || printf '監視: チームの担当が 1 つの指示で長く動き続けています。担当はターンを終えるまで、その間に送った指示が届きません。担当の会話記録で残りの作業量と終わる見込みを確かめ、見込みが立たなければ TaskStop で止めて、範囲か方式を変えてやり直して。\n%s' "$long" >&2
    exit 2
  }

  [ "$(jq length <<<"$tasks")" -gt 0 ] || [ -n "$(teammates)" ] || finish_claude
  # 判定役を待つ上限。後から来た Stop で古い監視が 1 分以内に終わるよう、1 分より短くする (実測は 1〜2 秒)。
  JUDGE_TIMEOUT=50

  tasks_dir=${TASK_MONITOR_TASKS_DIR:-/tmp/claude-$(id -u)/$(printf %s "$cwd" | sed 's#[/.]#-#g')/$sid/tasks}
  # 一時ディレクトリの場所は OS で違いうるため、既定の場所に無ければセッション ID で探す
  if [ ! -d "$tasks_dir" ]; then
    found=$(find "${TMPDIR:-/tmp}" /tmp -maxdepth 4 -type d -path "*/$sid/tasks" 2>/dev/null | head -n 1)
    [ -n "$found" ] && tasks_dir=$found
  fi
  # hook の timeout (86400 秒) より 10 分短い。打ち切られて黙って監視が消えるのを避けるため、
  # 判定役の待ち時間も含めた実経過時間で締切を見る。
  budget=${TASK_MONITOR_BUDGET_MIN:-1430}
  deadline=$(( $(date +%s) + budget * TASK_MONITOR_MINUTE ))
  # 待ち時間を 0 にしたテストでは締切も 0 になるため、締切を見ない
  [ "$TASK_MONITOR_MINUTE" -gt 0 ] || deadline=$(( $(date +%s) + 86400 ))
  ntasks=$(jq length <<<"$tasks")
  schema='{"type":"object","properties":{"status":{"type":"string","enum":["progressing","stalled","unclear"]},"reason":{"type":"string"}},"required":["status","reason"],"additionalProperties":false}'

  judge() {
    if [ -n "${TASK_MONITOR_JUDGE:-}" ]; then
      bash "$TASK_MONITOR_JUDGE"
    else
      "$py_bin" -I "$helper_dir/run-judge.py" "$JUDGE_TIMEOUT" "${cwd:-/}" claude -p --model haiku --setting-sources "" \
        --strict-mcp-config --tools "" --no-session-persistence \
        --system-prompt-file "$HOOK_DIR/task-monitor-judge-prompt.md" --json-schema "$schema" --output-format json
    fi
  }

  py_bin=$(command -v python3 || command -v python)

  superseded() { [ "$(cat "$state/gen" 2>/dev/null)" != "$gen" ]; }

  n=0 summary=
  while :; do
    interval=$(tm_interval $n)
    if [ $(( $(date +%s) + (interval * 60 + JUDGE_TIMEOUT * ntasks) * TASK_MONITOR_MINUTE / 60 )) -gt "$deadline" ]; then
      # 担当だけを見ていた場合は、報告するタスクが無いので黙って終える
      [ "$ntasks" -gt 0 ] || finish_claude
      printf '監視: hook の制限時間が近いため、監視をここで終えます。実行中のタスクと直近の判定は次のとおりです。各タスクの出力を確かめ、止まっていれば TaskStop で止めて、原因を調べ、直すか別の方法で元の目的をやり直してください。進んでいれば、ターンを終えると監視が始め直されます。\n%s' "$summary" >&2
      exit 2
    fi
    i=0
    while [ $i -lt "$interval" ]; do
      sleep "$TASK_MONITOR_MINUTE"
      superseded && exit 0
      i=$((i + 1))
    done
    check_teammates
    summary=
    # Windows の jq は改行を CRLF で出す
    for row in $(jq -r '.[] | @base64' <<<"$tasks" | tr -d '\r'); do
      task=$(base64 -d <<<"$row")
      id=$(jq -r .id <<<"$task")
      desc=$(jq -r '.description + " :: " + (.command // .agent_type // "")' <<<"$task")
      type=$(jq -r .type <<<"$task")
      out="$tasks_dir/$id.output"
      # Windows では、子の出力ファイルが会話記録へのリンクでなく空のファイルになる
      [ "$type" != subagent ] || [ -s "$out" ] || out="$team_dir/agent-$id.jsonl"
      if [ -e "$out" ]; then
        if [ "$type" = subagent ]; then cur=$(tm_excerpt "$out") act=; else cur=$(tail -c 3000 "$out") act=$(tm_activity "$out" "$helper_dir"); fi
        prev=$(cat "$state/prev-$id" 2>/dev/null || echo "(first check)")
        prev_act=$(cat "$state/prev-act-$id" 2>/dev/null || echo "(first check)")
        now=$(date +%s)
        since=$(( now - $(cat "$state/prev-time-$id" 2>/dev/null || echo $((now - interval * 60 * TASK_MONITOR_MINUTE / 60))) ))
        if raw=$( { printf 'TASK: %s\nSECONDS SINCE PREVIOUS CHECK: %s\n\nPREVIOUS:\n%s\n\nCURRENT:\n%s\n' \
                      "$desc" "$since" "$prev" "$cur"
                    [ -z "$act" ] || printf '\nPREVIOUS ACTIVITY:\n%s\n\nCURRENT ACTIVITY:\n%s\n' "$prev_act" "$act"; } | judge 2>/dev/null); then
          v=$(jq -sc 'if length == 1 and .[0].is_error == false and .[0].subtype == "success"
                      and (.[0].structured_output.status | IN("progressing", "stalled", "unclear"))
                      and (.[0].structured_output.reason | type == "string" and length > 0)
                      then .[0].structured_output else empty end' <<<"$raw" 2>/dev/null)
        else
          v=
        fi
        if [ -n "$v" ]; then
          status=$(jq -r .status <<<"$v") reason=$(jq -r .reason <<<"$v")
        else
          status=unclear reason="判定役から有効な判定を得られなかった"
        fi
        printf '%s' "$cur" > "$state/prev-$id"; printf '%s' "$act" > "$state/prev-act-$id"; printf '%s\n' "$now" > "$state/prev-time-$id"
      else
        cur= act= status=unclear reason="出力ファイルが見つからない"
      fi
      superseded && exit 0
      summary="$summary- $id ($desc): $status ($reason)"$'\n'
      [ -z "$act" ] || summary="$summary  動作状況: $(printf '%s' "$act" | paste -sd';' -)"$'\n'
      if [ "$status" != progressing ]; then
        printf '監視: バックグラウンドのタスク %s (%s) が進んでいない可能性があります (%s: %s)。出力ファイル %s の最新の内容を確かめて、止まっているなら TaskStop で止め、原因を調べて、直すか別の方法で、このタスクで達成しようとしていた元の目的をやり直して。\n動作状況:\n%s\n出力の末尾:\n%s\n' \
          "$id" "$desc" "$status" "$reason" "$out" "${act:-(子エージェントは会話記録で判定)}" "$(printf '%s' "$cur" | tail -c 800)" >&2
        exit 2
      fi
    done
    n=$((n + 1))
  done
}

# Codex の非同期フックは会話を再開しないため、実行中の記録が残る間は Stop で終了を保留します。
monitor_codex() {
  sessions=${TASK_MONITOR_CODEX_SESSIONS:-${CODEX_HOME:-$HOME/.codex}/sessions}
  run="$state/running"
  mkdir -p "$run"

  field() { jq -r "$1 // empty" <<<"$in"; }
  # 子への宛先 (agent_path・その末尾の名前・id) から、このセッションの子の rollout の id を返す。
  # 別のセッションにも同じ名前の子がいるため、親 (parent_thread_id) がこのセッションのものだけを見る。
  # 同じ名前の子を作り直した場合に備え、いちばん新しい rollout の子を選ぶ
  resolve_agent() {
    local r id best= newest= rollouts
    rollouts=$(find "$sessions" -name 'rollout-*.jsonl' -mmin -1440 2>/dev/null)
    while IFS= read -r r; do
      [ -n "$r" ] || continue
      # Git Bash は / で始まる引数を Windows のパスに書き換えるため、宛先の agent_path を書き換えずに渡す
      id=$(head -n 1 "$r" | MSYS2_ARG_CONV_EXCL="*" jq -r --arg t "$1" --arg sid "$sid" '.payload | select(.parent_thread_id == $sid)
        | select(.id == $t or .agent_path == $t or (.agent_path // "" | endswith("/" + $t))) | .id' 2>/dev/null)
      [ -n "$id" ] && { [ -z "$newest" ] || [ "$r" -nt "$newest" ]; } && best=$id newest=$r
    done <<<"$rollouts"
    [ -n "$best" ] && printf '%s\n' "$best"
  }
  # プロセスの環境変数を 1 行 1 つで返す。プロセスが無ければ失敗する。読めなければ空を返す
  proc_env() {
    local args all again
    case $os in
      Linux) [ -e "/proc/$1" ] && { tr '\0' '\n' 2>/dev/null < "/proc/$1/environ" || :; } ;;
      # macOS の ps -E は引数のあとに環境変数を空白でつないで出す。OS 付属のコマンドは環境変数を出さない。
      # 読む間に別のコマンドへ置き換わると引数を環境変数と取り違えるため、前後の引数が違えば読めなかった扱いにする
      Darwin) args=$(ps -ww -o command= -p "$1") && all=$(ps -E -ww -o command= -p "$1") &&
        again=$(ps -ww -o command= -p "$1") || return 1
        [ "$args" = "$again" ] || return 0
        case $all in "$args" | "$args "*) printf '%s\n' "${all#"$args"}" | tr ' ' '\n' ;; esac ;;
    esac
  }
  # Codex が直接起動したプロセス (コマンドごとの起点) から、動いているコマンドの呼出し ID を出す。Codex は
  # コマンドのプロセスへ CODEX_TOOL_CALL_ID を渡し、Linux の sandbox の外側のプロセスや macOS のシェルが
  # それを持ち続ける。環境変数を読めない起点 (HOME も無い。macOS の OS 付属のコマンドなど) があれば、
  # 記録したどのコマンドかを判定できないので失敗を返す。読めて ID の無い起点は hook や MCP サーバーなので数えない。
  # 起点が自分で ID だけを消して HOME を残すと、動いていても見落とす。
  # hook は Codex から新しいセッションで起動されるため、自分のプロセスグループの先頭の親が Codex になる
  live_command_ids() {
    local pg root x e unknown=
    pg=$(ps -o pgid= -p $$)
    root=${TASK_MONITOR_CODEX_PID:-$(ps -o ppid= -p $pg)}
    root=$(( root )) && [ "$root" -gt 1 ] || return 1
    for x in $(ps -A -o pid=,ppid= | awk -v r="$root" -v g="$pg" '$2 == r && $1 != g { print $1 }'); do
      e=$(proc_env "$x") || continue
      case $'\n'$e in
        *$'\n'CODEX_TOOL_CALL_ID=*) sed -n 's/^CODEX_TOOL_CALL_ID=//p' <<<"$e" | head -n 1 ;;
        *$'\n'HOME=*) ;;
        *) unknown=1 ;;
      esac
    done
    [ -z "$unknown" ]
  }
  # Stop で確認できた呼び出しだけを待つ。OS がプロセスの環境を隠す場合は、このスレッドの終了通知を照合し、
  # それでも状態が分からない呼び出しは、セッション ID を受け取ったエージェントへ一度だけ確認を戻す。
  prune_commands() {
    local files=("$run"/cmd-*) live= finished= complete= f id command
    [ -e "${files[0]}" ] || return 0
    os=$(uname -s)
    case $os in
      Linux | Darwin) if live=$(live_command_ids); then complete=1; fi ;;
    esac
    if [ -z "$complete" ] && [ -r "$transcript" ]; then
      finished=$(jq -Rr --arg sid "$sid" 'fromjson? | select(.type == "event_msg") | .payload
        | select(.thread_id == $sid and .type == "item_completed") | .item
        | select(.type == "CommandExecution" and (.status == "completed" or .status == "failed" or .status == "declined")) | .id' "$transcript")
    fi
    for f in "${files[@]}"; do
      id=${f##*/cmd-}
      grep -qxF -- "$id" <<<"$live" && continue
      if [ -z "$complete" ] && ! grep -qxF -- "$id" <<<"$finished"; then
        command=$(jq -r .command "$f" 2>/dev/null) || continue
        check_list+=$'\n- '"$command"
      fi
      rm -f "$f"
    done
  }
  num() { cat "$state/$1" 2>/dev/null || echo 0; }

  # 子エージェント自身のツール呼出し (agent_id がある) は子が扱う。親の記録・間隔を変えない。
  # 子のコマンドは親からは write_stdin で待てない
  case $mode in
    pre-bash|pre-wait|post-followup|post-close) [ -n "$(field .agent_id)" ] && exit 0 ;;
  esac

  case $mode in
    pre-bash)
      id=$(field .tool_use_id); [ -n "$id" ] && jq -c '{command: .tool_input.command}' <<<"$in" > "$run/cmd-$id" ;;
    post-bash)
      id=$(field .tool_use_id); [ -n "$id" ] && rm -f "$run/cmd-$id" ;;
    subagent-start)
      id=$(field .agent_id); [ -n "$id" ] && printf '{}\n' > "$run/agent-$id" && rm -f "$state/round" ;;
    post-followup)
      # 終わった子への再依頼では SubagentStart が発火しない。宛先 (agent_path か id) から子の rollout を探し、
      # その id で記録する。子のターンが終わると SubagentStop が同じ id で記録を消す。
      target=$(field .tool_input.target)
      [ -n "$target" ] || exit 0
      id=$(resolve_agent "$target")
      # 前回の Stop の後に終わった子は seen に残っているため、seen からも消して新しいタスクとして数える
      [ -n "$id" ] && printf '{}\n' > "$run/agent-$id" && rm -f "$state/round" &&
        { [ ! -f "$state/seen" ] || { grep -vxF "agent-$id" "$state/seen" > "$state/seen.new"; mv "$state/seen.new" "$state/seen"; }; } ;;
    post-close)
      # 止めた子に SubagentStop が来るとは限らない。記録が残ると、止めた子を待つよう指示し続けるため消す
      target=$(field .tool_input.target)
      [ -n "$target" ] || exit 0
      id=$(resolve_agent "$target")
      [ -n "$id" ] && rm -f "$run/agent-$id" ;;
    subagent-stop)
      id=$(field .agent_id); [ -n "$id" ] && rm -f "$run/agent-$id" ;;
    pre-wait)
      # 待つたびに 10・20・40 分と進める。Stop を挟まずに待ち続けても間隔が進み、新しいタスクの起動で 0 に戻る。
      round=$(num round)
      ms=$(( $(tm_interval "$round") * 60000 ))
      printf '%s\n' $((round + 1)) > "$state/round"; : > "$state/waited"
      jq -c --argjson ms "$ms" '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "allow",
        updatedInput: ((.tool_input // {}) + {timeout_ms: $ms})}}' <<<"$in" ;;
    post-wait)
      ctx=
      for f in "$run"/agent-*; do
        [ -e "$f" ] || continue
        id=${f##*/agent-}
        r=$(ls -t "$sessions"/*/*/*/rollout-*"$id"*.jsonl 2>/dev/null | head -n 1)
        [ -n "$r" ] && ctx="$ctx## 子 $id"$'\n'"$(tm_excerpt "$r" 1500)"$'\n'
      done
      [ -n "$ctx" ] && jq -cn --arg c "$ctx" --arg criteria "$(tm_progress_criteria)" '{hookSpecificOutput: {hookEventName: "PostToolUse", additionalContext:
        ("監視: 待機中の子の最新の内容です。完了した子の結果は回収してください。まだ実行中の子は目的の結果へ進んでいるかを判断し、止まっていれば close_agent か interrupt_agent で止めて、原因を調べ、直すか別の方法で元の目的をやり直してください。\n進捗の判断基準:\n" + $criteria + "\n\n" + $c)}}' ;;
    stop)
      transcript=$(field .transcript_path)
      check_list= notice=
      prune_commands
      if [ -n "$check_list" ]; then
        notice="監視 hook では次の呼び出しの状態を確認できません。ツールの返答を確認し、実行中のセッション ID が返っていたものだけ結果を回収してください。起動拒否・終了済みなら、この確認は完了です。$check_list"
      fi
      items=$(ls "$run")
      if [ -z "$items" ]; then
        tm_reset "$state"
        pending=$(pending_change) || exit 1
        if [ -n "$pending" ]; then notice="${notice:+$notice$'\n'}$pending"; fi
        [ -z "$notice" ] || jq -cn --arg reason "$notice" '{decision: "block", reason: $reason}'
        exit 0
      fi
      [ -z "$notice" ] || notice=$'\n'"$notice"
      lines=0; [ -f "$transcript" ] && lines=$(wc -l < "$transcript")
      [ -f "$state/seen" ] || : > "$state/seen"
      new=$(printf '%s\n' "$items" | comm -23 - "$state/seen")
      if [ -n "$new" ]; then
        # 子の起動・再依頼は hook で 0 に戻している (その後の wait_agent で進んでいれば、それを使う)。
        # コマンドには起動時に戻す hook がないため、新しいコマンドがあればここで 0 に戻す
        case $'\n'"$new" in *$'\n'cmd-*) round=0 ;; *) round=$(num round) ;; esac
        idle=0
      elif [ "$lines" -gt "$(num mark)" ] &&
           tail -n +"$(( $(num mark) + 1 ))" "$transcript" | jq -R -e -n '
             [inputs | fromjson? | select(.type == "response_item") | .payload.type
              | select(. == "function_call" or . == "custom_tool_call" or . == "local_shell_call")] | length > 0' >/dev/null; then
        # wait_agent で待った場合は pre-wait が間隔を進めている。write_stdin で待った場合だけここで進める
        if [ -e "$state/waited" ]; then round=$(num round); else round=$(( $(num round) + 1 )); fi
        idle=0
      else
        round=$(num round) idle=$(( $(num idle) + 1 ))
      fi
      list=$(for i in $items; do
        case $i in
          (cmd-*) printf -- '- バックグラウンドのコマンド: %s\n' "$(jq -r .command "$run/$i")" ;;
          (agent-*) printf -- '- 子エージェント: %s\n' "${i#agent-}" ;;
        esac
      done)
      if [ "$idle" -ge 3 ]; then
        rm -f "$run"/*; tm_reset "$state"
        jq -cn --arg n "$notice" --arg l "$list" '{decision: "block", reason: ("監視: 実行中として記録したタスクを見に行かないまま 3 回ターンを終えたため、監視をやめました。残っているタスクの状態を確かめ、利用者へ報告して終えてください。\n" + $l + $n)}'
        exit 0
      fi
      printf '%s\n' "$round" > "$state/round"; printf '%s\n' "$idle" > "$state/idle"
      printf '%s\n' "$lines" > "$state/mark"; printf '%s\n' "$items" > "$state/seen"; rm -f "$state/waited"
      ms=$(( $(tm_interval "$round") * 60000 ))
      jq -cn --arg n "$notice" --arg l "$list" --arg ms "$ms" --arg criteria "$(tm_progress_criteria)" '{decision: "block", reason: ("監視: まだ終わっていないタスクがあります。\n" + $l + "\n" +
        "子エージェントは wait_agent で、コマンドは空の write_stdin (yield_time_ms は " + $ms + ") で待ってから最新の内容を確かめてください。完了していれば結果を回収し、進んでいれば続けて待ってください。止まっていれば close_agent / interrupt_agent か write_stdin の割込みで止め、原因を調べて、直すか別の方法で元の目的をやり直して。" + $n + "\n進捗の判断基準:\n" + $criteria)}' ;;
  esac
  exit 0
}

case $agent in
  claude) monitor_claude ;;
  codex) monitor_codex ;;
esac
