#!/usr/bin/env bash
set -eu -o pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd -P)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
case "$(uname -s)" in
  MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict USERPROFILE="$(cygpath -w "$HOME")" ;;
esac
fixture="$tmp/fixture"
export KATA_EVENTS="$HOME/events.jsonl"
unset HC_TERMINAL_ID GH_REPO CDPATH SKILL_CHECK_NOTE AGENT_DELEGATED_SESSION T3CODE_THREAD_ID
mkdir -p "$HOME/.agent-shared" "$HOME/.gemini/config" "$tmp/workspace"
ln -s "$repo/antigravity/hooks" "$HOME/.gemini/config/hooks"
ln -s "$repo/agent-shared/hooks" "$HOME/.agent-shared/hooks"
ln -s "$repo/agent-shared/bin" "$HOME/.agent-shared/bin"
cd "$tmp/workspace"

conversation=one
transcript=first
steps=0
invoke() {
  local command
  command=$(jq -ej --arg group "$1" --arg event "$2" \
    '.[$group][$event][] | if has("hooks") then select(.matcher == "run_command") | .hooks[] else . end | select(.type == "command") | .command' "$repo/antigravity/hooks.json") || return
  jq -n --arg session "$conversation" --arg transcript "$transcript" --arg cwd "$PWD" --arg why "${why:-NO_TOOL_CALL}" \
    --arg event "$2" --arg prompt "${3:-}" --argjson steps "$steps" --arg tool_dir "${tool_dir:-$PWD}" \
    --arg call "${call_id:-test-call}" --argjson index "${step_index:-5}" --arg error "${tool_error:-}" --arg root "${root_conversation:-$conversation}" \
    '{conversationId:$session, rootConversationId:$root, transcriptPath:$transcript, cwd:$cwd, hookEventName:$event,
      lastUserInput:$prompt} + (if $steps == null then {} else {initialNumSteps:$steps} end)
      + (if $event == "Stop" then {fullyIdle:true,terminationReason:$why} else {} end)
      + (if $event == "PostToolUse" then {stepIdx:$index,toolCall:{id:$call,name:"run_command",args:{CommandLine:$prompt,Cwd:$tool_dir}}} else {} end)
      + (if $error == "" then {} else {error:$error} end)' | bash -c "$command"
}

check() {
  if ! jq -es "length == 1 and (.[0] | $2)" >/dev/null; then
    echo "FAIL: $1" >&2
    return 1
  fi
  echo "ok: $1"
}

lookup() { invoke personal-memory PreInvocation "$1"; }
empty='. == {}'
context='.injectSteps[0].systemMessage.systemMessage'
record="$repo/agent-shared/kata/scripts/kata-record.py"
ANTIGRAVITY_CONVERSATION_ID=one python3 "$record" --json '{"harness":"agy","playbook":"kata","run_id":"switch","status":"running","required_checks":["verify"]}' >/dev/null
invoke kata-entry Stop | check "unfinished change continues" '.decision == "continue" and (.reason | contains("verify"))'
why=USER_CANCELED invoke kata-entry Stop | check "user cancellation wins" "$empty"
why=ERROR invoke kata-entry Stop | check "CLI failure can stop" "$empty"
root_conversation=parent invoke kata-entry Stop | check "child can stop" "$empty"
conversation=other invoke kata-entry Stop | check "unrelated conversation can stop" "$empty"
echo verified > proof
log="$HOME/.gemini/antigravity-cli/brain/one/.system_generated/logs/transcript.jsonl"
mkdir -p "$(dirname "$log")"
jq -cn '{type:"GENERIC",status:"DONE",created_at:now,step_index:1,exit_code:0,content:"verified"}' > "$log"
jq -cn --arg log "$log" '{run_id:"switch",status:"done",acceptance:"pass",tests:{status:"pass"},checks:{verify:{status:"pass",line:1,evidence:$log,targets:["proof"]}}}' | python3 "$record" >/dev/null
invoke kata-entry Stop | check "verified change can stop" "$empty"
invoke personal-memory SessionStart | check "startup without memory" "$empty"
lookup '' | check "empty prompt" "$empty"
lookup $' \n\t　' | check "whitespace-only prompt" "$empty"
echo '{"type":"USER_INPUT","step_index":0,"content":"Quartz"}' >"$transcript"
state="$HOME/.local/state/agent-memory"
python3 "$repo/agent-shared/bin/memory-sqlite" init >/dev/null
mv "$state/personal.sqlite3" "$tmp/backup"
lookup Quartz | check "missing database gives a warning and still passes the prompt" \
  "(.terminationBehavior != \"terminate\") and ($context | contains(\"personal-memory-warning\") and contains(\"SKILL.md\"))"
mv "$tmp/backup" "$state/personal.sqlite3"
revision=$(python3 "$repo/agent-shared/bin/memory-sqlite" status | jq -ej .revision)
jq -n --arg rev "$revision" '{base:$rev, changes:{"MEMORY.md":"# Index","quartz.md":"# Quartz"}}' >"$tmp/patch"
python3 "$repo/agent-shared/bin/memory-sqlite" patch "$revision" "$tmp/patch" fixture MEMORY.md quartz.md >/dev/null
invoke personal-memory SessionStart | check "startup with committed index" "$context | contains(\"# Index\")"
reminder=$(bash "$HOME/.agent-shared/hooks/skill-check-note.sh" antigravity </dev/null | jq -ce .hookSpecificOutput.additionalContext)
lookup Quartz | check "retry returns the memory and a single skill reminder" \
  "$context | startswith(\"[記憶検索]\") and contains(\"quartz.md\") and (split($reminder) | length == 2)"
lookup Quartz | check "same input in the same step is skipped" "$empty"
SKILL_CHECK_NOTE=off conversation=off lookup Quartz | check "disabled reminder keeps memory lookup" \
  "$context | contains(\"quartz.md\") and (contains(\"SKILL.md\") | not)"
mkdir "$tmp/python-fallback"
printf '#!/usr/bin/env bash\nexit 1\n' >"$tmp/python-fallback/python3"
# Windows の実行ファイルは隣の DLL や .shim を読むので、symlink では起動できない
printf '#!/usr/bin/env bash\nexec "%s" "$@"\n' "$(command -v python3)" >"$tmp/python-fallback/python"
chmod +x "$tmp/python-fallback/python3" "$tmp/python-fallback/python"
PATH="$tmp/python-fallback:$PATH" conversation=fallback lookup Quartz |
  check "memory lookup falls back to working python" "(.terminationBehavior != \"terminate\") and ($context | contains(\"quartz.md\"))"
steps=2
echo '{"type":"GENERIC","step_index":1,"content":"tool result"}' >>"$transcript"
lookup Quartz | check "additional tool steps do not repeat the lookup" "$empty"
echo '{"type":"USER_INPUT","step_index":2,"content":"Quartz"}' >>"$transcript"
lookup Quartz | check "new user entry with identical text gets both messages" \
  "$context | contains(\"quartz.md\") and contains(\"SKILL.md\")"
steps=null
rm "$transcript"
lookup Quartz | check "missing step and transcript still look up the prompt" "$context | contains(\"quartz.md\")"
lookup Quartz | check "unidentified turn cannot suppress the next lookup" "$context | contains(\"quartz.md\")"
echo '{"type":"PLANNER_RESPONSE"}' >"$transcript"
lookup Quartz | check "transcript without user entries is inconclusive" "$context | contains(\"quartz.md\")"
lookup Quartz | check "unidentified repeat is processed" "$context | contains(\"quartz.md\")"
steps=4
lookup Mica | check "changed prompt is processed" "$context | startswith(\"[記憶検索]\")"
lookup Quartz | check "previous prompt after another input is processed" "$context | contains(\"quartz.md\")"
conversation=two
lookup Quartz | check "another conversation is processed" "$context | contains(\"quartz.md\")"
transcript=second
echo '{"type":"USER_INPUT","step_index":0,"content":"Quartz"}' >"$transcript"
lookup Quartz | check "another transcript is processed" "$context | contains(\"quartz.md\")"
lookup Mica >"$tmp/first.json" &
first_pid=$!
lookup Mica >"$tmp/second.json"
wait "$first_pid"
jq -es 'length == 2 and (map(select(. == {})) | length == 1)
  and (map(select(.injectSteps[0].systemMessage.systemMessage | type == "string")) | length == 1)' \
  "$tmp/first.json" "$tmp/second.json" >/dev/null
echo "ok: overlapping invocations inject once"
capture() { invoke outward-write-readback PostToolUse "$1"; }
emit() { invoke outward-write-readback PostInvocation; }
capture 'gh issue comment https://github.com/example/project/issues/1' | check "tool result stays intact" "$empty"
capture 'gh issue comment https://github.com/example/project/issues/2' | check "second notification queued" "$empty"
transcript=other
emit | check "other transcript cannot consume notifications" "$empty"
transcript=second
emit | check "both readback notifications injected" "$context | contains(\"issues/1\") and contains(\"issues/2\")"
emit | check "readback injected only once" "$empty"
mkdir "$tmp/tool-workspace"
mkdir "$tmp/bin"
export GH_CALLS="$tmp/gh-calls" TOOL_CWD="$tmp/tool-workspace"
cat >"$tmp/bin/gh" <<'SH'
#!/usr/bin/env bash
if [ "$PWD" -ef "$TOOL_CWD/../other" ]; then
  project=other
elif [ "$PWD" -ef "$TOOL_CWD" ]; then
  project=project
else
  exit 1
fi
printf '%s\n' "$*" >>"$GH_CALLS"
case "$*" in
  'pr view 17 --json url --jq .url --repo example/project'|'pr view 17 --repo example/project --json url --jq .url')
    echo https://github.com/example/project/pull/17 ;;
  'pr view 17 --json url --jq .url') echo "https://github.com/${GH_REPO:-example/$project}/pull/17" ;;
  'pr view --json url --jq .url') echo https://github.com/example/project/pull/23 ;;
  'issue view 17 --json url --jq .url'|'issue view 23 --json url --jq .url'|'issue view 34 --json url --jq .url'|'issue view 42 --json url --jq .url')
    echo "https://github.com/example/project/issues/$3" ;;
  'issue view 34 --json url --jq .url --repo example/other')
    echo https://github.com/example/other/issues/34 ;;
  'issue view https://github.com/example/'*'/issues/'*' --json body --jq .body'|'pr view https://github.com/example/'*'/pull/'*' --json body --jq .body')
    echo body ;;
  *) exit 1 ;;
esac
SH
chmod +x "$tmp/bin/gh"
# Windows の Python は拡張子の無いスクリプトを起動できないため、.cmd の入口を添える
case "$(uname -s)" in
  MINGW* | MSYS*) printf '@"%s" "%%~dp0gh" %%*\r\n' "$(cygpath -w "$BASH")" >"$tmp/bin/gh.cmd" ;;
esac
export PATH="$tmp/bin:$PATH"
cat >>"$transcript" <<'JSON'
{"type":"GENERIC","step_index":5,"content":"https://github.com/example/project/issues/41"}
{"type":"GENERIC","step_index":6,"content":"https://github.com/example/project/issues/99"}
JSON
tool_dir="$TOOL_CWD" capture 'gh issue create --title example' | check "create queues the matching tool result" "$empty"
emit | check "created issue body fetched" "$context | contains(\"issues/41 の本文を取得した\")"
echo '{"toolCall":{"id":"from-id"},"result":{"stdout":"https://github.com/example/project/issues/41"}}' >>"$transcript"
step_index=7 call_id=from-id tool_dir="$TOOL_CWD" capture 'gh issue create --title example' | check "result matched by call ID" "$empty"
emit | check "issue from matching call fetched" "$context | contains(\"issues/41 の本文を取得した\")"
step_index=8 tool_dir="$TOOL_CWD" capture 'gh pr edit 17 --body-file - --repo example/project' | check "numbered edit queues notice" "$empty"
emit | check "numbered PR body fetched in tool cwd" "$context | contains(\"pull/17 の本文を取得した\")"
step_index=8 tool_dir="$TOOL_CWD" capture 'gh pr edit 17 --body-file -' | check "numbered edit uses local repository" "$empty"
emit | check "local PR body fetched" "$context | contains(\"pull/17 の本文を取得した\")"
step_index=9 tool_dir="$TOOL_CWD" capture 'gh pr comment --body "message 37"' | check "current branch comment queues notice" "$empty"
emit | check "current branch PR resolved" "$context | contains(\"pull/23 のコメント本文は未取得\")"
notice() {
  step_index=${step_index:-10} tool_dir="${tool_dir:-$TOOL_CWD}" capture "$1" | check "capture $1" "$empty" >&2
  emit
}
for redirect in '2>/dev/null' '2>>err.log' '2>&1' '3<&0' '&>err.log' '2>|err.log' '3<input'; do
  notice "gh pr comment --body x $redirect" | check "current PR with $redirect" "$context | contains(\"pull/23 のコメント本文は未取得\")"
done
notice 'gh pr edit --add-label y 2>err.log' | check "edit with stderr redirect" "$context | contains(\"pull/23 の本文を取得した\")"
notice 'gh issue edit --title fixed 17 >out' | check "number separated from redirect is an issue argument" "$context | contains(\"issues/17 の本文を取得した\")"
for flag in --remove-type --remove-parent; do
  notice "gh issue edit $flag 17" | check "issue after $flag" "$context | contains(\"issues/17 の本文を取得した\")"
done
notice 'gh issue edit 23 34 --add-label X' | check "both issues fetched" \
  "$context | contains(\"issues/23 の本文を取得した\") and contains(\"issues/34 の本文を取得した\")"
notice 'gh issue edit 23 35 --add-label X' | check "unresolved issue identified alongside fetched issue" \
  "$context | contains(\"issues/23 の本文を取得した\") and contains(\"#35\") and contains(\"未取得\")"
notice 'GH_REPO=example/other gh pr edit 17 --title fixed' | check "prefixed repository selected" \
  "$context | contains(\"example/other/pull/17 の本文を取得した\")"
mkdir "$TOOL_CWD/../other"
notice 'cd ../other && gh pr edit 17 --title fixed' | check "repository after cd selected" \
  "$context | contains(\"example/other/pull/17 の本文を取得した\")"
: >"$GH_CALLS"
notice 'cd "$destination" && gh pr edit 17 --title fixed' | check "unknown directory leaves target unresolved" \
  "$context | contains(\"未取得\")"
[ ! -s "$GH_CALLS" ]
echo '{"type":"GENERIC","step_index":11,"content":"https://github.com/example/project/issues/42"}' >>"$transcript"
step_index=11 notice 'gh issue edit 17 --title fixed >/dev/null && gh issue view 42 --json url --jq .url' |
  check "explicit target takes precedence over unrelated output" "$context | contains(\"issues/17 の本文を取得した\") and (contains(\"issues/42\") | not)"
git init -q -b main "$fixture"
git -C "$fixture" -c user.name=test -c user.email=test@example.invalid \
  -c commit.gpgSign=false commit --allow-empty -qm fixture
git clone -q "$fixture" "$tmp/tool-workspace/source"
tool_dir="$tmp/tool-workspace" capture 'git -C source push origin main' | check "command in tool directory is captured" "$empty"
emit | check "relative git directory resolves against the tool cwd" "$context | contains(\"ローカル main と一致\")"
notice 'git -C source push origin main && gh pr edit 17 --title fixed' |
  check "compound command retains the shared push verification" "$context | contains(\"ローカル main と一致\")"
echo '{"type":"GENERIC","step_index":12,"content":"https://github.com/example/project/pull/73"}' >>"$transcript"
for create in 'gh pr create --draft --title Fix --body Done' 'gh pr create --fill --title Fix' \
  'gh pr create --title Fix --body Done | tee created.log' \
  'git -C source push origin main && gh pr create --title release --body ready'; do
  step_index=12 notice "$create" | check "created PR from $create" "$context | contains(\"pull/73 の本文を取得した\")"
done
step_index=5 notice $'# Create issue\ngh issue create --title Fix' |
  check "comment before create preserves its URL" "$context | contains(\"issues/41 の本文を取得した\")"
for help in --help -h --help=true --help=TrUe -h=true -h=invalid --help=invalid; do
  step_index=5 notice "gh issue create $help" | check "help produces no readback" "$empty"
done
notice "gh issue edit --title '-h' 17" | check "short help flag used as a title" "$context | contains(\"issues/17 の本文を取得した\")"
notice "gh issue comment --body '--help' 17" | check "long help flag used as a body" "$context | contains(\"issues/17 のコメント本文は未取得\")"
notice 'gh issue edit --help=false 17 --title fixed' | check "disabled help keeps the edit" "$context | contains(\"issues/17 の本文を取得した\")"
notice 'gh issue edit -h=false 17 --title fixed' | check "disabled short help keeps the edit" "$context | contains(\"issues/17 の本文を取得した\")"
for other_output in 'gh pr view 73' 'tee < previous.log'; do
  step_index=12 notice "gh pr create --title Fix --body Done; $other_output" |
    check "unrelated output cannot identify a created PR" "$context | contains(\"URL を特定できなかった\")"
done
notice "gh issue edit '#17' '#23' --remove-type" | check "hash-prefixed targets" \
  "$context | contains(\"issues/17 の本文を取得した\") and contains(\"issues/23 の本文を取得した\")"
for targets in 'https://github.com/example/other/issues/23 34' '34 https://github.com/example/other/issues/23'; do
  notice "gh issue edit $targets --add-label triage" | check "all issues use the URL repository" \
    "$context | contains(\"other/issues/23 の本文を取得した\") and contains(\"other/issues/34 の本文を取得した\")"
done
notice 'export GH_REPO=example/other && gh pr edit 17 --title fixed' | check "exported repository selected" \
  "$context | contains(\"other/pull/17 の本文を取得した\")"
notice 'GH_REPO=example/other; export GH_REPO; gh pr edit 17 --title fixed' | check "export of assigned shell variable" \
  "$context | contains(\"other/pull/17 の本文を取得した\")"
GH_REPO=example/other notice 'unset GH_REPO && gh pr edit 17 --title fixed' | check "unset clears inherited repository" \
  "$context | contains(\"project/pull/17 の本文を取得した\")"
: >"$GH_CALLS"
notice 'export GH_REPO="$destination" && gh pr edit 17 --title fixed' | check "unresolved export skips lookup" \
  "$context | contains(\"#17\") and contains(\"未取得\")"
[ ! -s "$GH_CALLS" ]
notice 'GH_REPO=example/other gh pr edit 17 --title first && gh pr edit 17 --title second' |
  check "repository prefix applies to one write" "$context | split(\"\n\") | length == 2 and (.[0] | contains(\"other/pull/17\")) and (.[1] | contains(\"project/pull/17\"))"
notice 'gh issue edit 17 --title first && gh issue edit 42 --title second' | check "both writes reported in order" \
  "$context | split(\"\n\") | length == 2 and (.[0] | contains(\"issues/17 の本文を取得した\")) and (.[1] | contains(\"issues/42 の本文を取得した\"))"
for fallback in 'gh issue comment 17 --body triage' 'gh issue edit 42 --title fallback' \
  $'\n(gh issue edit 42 --title fallback; gh issue comment 17 --body triage)'; do
  notice "gh issue edit 17 --add-label triage || $fallback" | check "only the edit before the fallback is reported" \
    "$context | split(\"\n\") | length == 1 and (.[0] | contains(\"issues/17 の本文を取得した\"))"
done
notice 'true || gh issue edit 42 --title fallback' | check "a fallback alone cannot queue a notice" "$empty"
notice 'true || { echo retry >&2; { echo nested; }; gh issue edit 42 --title fallback; }' |
  check "an edit inside a nested brace fallback is skipped" "$empty"
notice 'true || { echo fallback; git -C source push origin main; }; gh issue edit 17 --title next' |
  check "only the edit after the brace fallback is reported" \
    "$context | split(\"\n\") | length == 1 and (.[0] | contains(\"issues/17 の本文を取得した\"))"
notice $'true || (echo fallback) | gh issue edit 42 --body-file -\ngh issue edit 17 --title next' |
  check "the whole fallback pipeline is conditional" \
    "$context | split(\"\n\") | length == 1 and (.[0] | contains(\"issues/17 の本文を取得した\"))"
notice $'true || unused=1\ngh issue edit 17 --title next' |
  check "a fallback assignment ends at the newline" "$context | contains(\"issues/17 の本文を取得した\")"
notice 'export GH_REPO=example/other; export -n GH_REPO; gh pr edit 17 --title first && export GH_REPO && gh pr edit 17 --title second' |
  check "removing export retains the shell variable for re-export" \
    "$context | split(\"\n\") | length == 2 and (.[0] | contains(\"project/pull/17 の本文を取得した\")) and (.[1] | contains(\"other/pull/17 の本文を取得した\"))"
git clone -q "$fixture" "$tmp/other"
GH_REPO=example/parent notice '(cd ../other && export GH_REPO=example/child && (export -n GH_REPO && gh pr edit 17 --title nested) && gh pr edit 17 --title first && git push origin main); gh pr edit 17 --title second && git -C source push origin main' |
  check "nested subshells restore the directory, repository and export status" \
    "$context | split(\"\n\") | length == 5 and (.[0] | contains(\"other/pull/17 の本文を取得した\")) and (.[1] | contains(\"child/pull/17 の本文を取得した\")) and (.[2] | contains(\"ローカル main と一致\")) and (.[3] | contains(\"parent/pull/17 の本文を取得した\")) and (.[4] | contains(\"ローカル main と一致\"))"
mkdir "$TOOL_CWD/source/tests"
for move in 'cd ./source && cd tests' 'cd ./source/tests && cd ..' 'cd ./source && cd .'; do
  notice "$move && git push origin main" | check "push after $move" "$context | contains(\"ローカル main と一致\")"
done
notice 'cd source/missing/.. && git push origin main' | check "cd cannot traverse a missing directory before .." \
  "$context | contains(\"作業ディレクトリを特定できず\")"
for move in 'cd' 'cd -' 'cd -P source' 'cd "$destination"' 'cd `pwd`' 'cd ~' 'cd s*' 'cd s?urce' 'cd [s]ource'; do
  notice "$move && git push origin main" | check "push after $move has no known directory" "$context | contains(\"作業ディレクトリを特定できず\")"
done
CDPATH=.. notice 'cd source && git push origin main' | check "CDPATH leaves a bare directory unresolved" "$context | contains(\"作業ディレクトリを特定できず\")"
notice 'gh issue edit 17 --title fixed && cd ./missing && git push origin main' | check "missing push directory preserves earlier notice" \
  "$context | split(\"\n\") | length == 2 and (.[0] | contains(\"issues/17 の本文を取得した\")) and (.[1] | contains(\"照合できなかった\"))"
step_index=12 notice 'gh pr create --title Fix --body Done |& tee created.log' |
  check "tee forwards the create result from both streams" "$context | contains(\"pull/73 の本文を取得した\")"
echo '{"type":"GENERIC","step_index":13,"content":"already exists: https://github.com/example/project/pull/73"}' >>"$transcript"
: >"$GH_CALLS"
step_index=13 tool_error="exit status 1" notice 'gh pr create --fill |& tee created.log' |
  check "failed creation does not adopt an existing PR URL" "$context | contains(\"URL を特定できなかった\")"
[ ! -s "$GH_CALLS" ]
step_index=12 notice 'gh pr create --title Fix --body Done |& tee < previous.log' |
  check "redirected tee can introduce an unrelated URL" "$context | contains(\"URL を特定できなかった\")"
git clone -q "$fixture" "$TOOL_CWD/other repo"
step_index=12 notice 'git -C "other repo" push origin main && gh pr create --fill' |
  check "push in a quoted directory leaves a unique PR creation URL" \
    "$context | contains(\"ローカル main と一致\") and contains(\"pull/73 の本文を取得した\")"
tool_dir="$tmp/other" step_index=12 notice "git -c 'user.name=Example User' push origin main && gh pr create --fill" |
  check "push with a quoted config value and PR creation are both verified" \
    "$context | contains(\"ローカル main と一致\") and contains(\"pull/73 の本文を取得した\")"
for options in '--no-pager -C source' '-C .. -C tool-workspace/source'; do
  step_index=12 notice "git $options push origin main && gh pr create --fill" |
    check "push after $options and PR creation are both verified" \
      "$context | contains(\"ローカル main と一致\") and contains(\"pull/73 の本文を取得した\")"
done
for options in '--git-dir "other repo/.git"' '--git-dir="other repo/.git"' '-C source -c remote.origin.url=../another'; do
  step_index=12 notice "git $options push origin main && gh pr create --fill" |
    check "overridden Git destination leaves the push unverified and the PR verified" \
      "$context | split(\"\n\") | length == 2 and (.[0] | contains(\"push\") and contains(\"照合できなかった\")) and (.[1] | contains(\"pull/73 の本文を取得した\"))"
done
step_index=12 notice 'git -C "other repo" log --grep push && gh pr create --fill' |
  check "push in a git log argument is another possible source of output" "$context | contains(\"URL を特定できなかった\")"
notice 'cd ../other && git push origin main && gh pr edit 17 --title fixed' | check "push verified in changed directory" \
  "$context | contains(\"ローカル main と一致\") and contains(\"other/pull/17 の本文を取得した\")"
notice 'cd "$destination" && git -C source push origin main' | check "push after unresolved cd stays unverified" \
  "$context | contains(\"照合できなかった\") and (contains(\"ローカル main と一致\") | not)"
steps=6
invoke personal-memory SessionStart | check "startup uses SQLite" "$context | contains(\"# Index\")"
lookup Quartz | check "lookup uses SQLite" "$context | contains(\"quartz.md\")"
mv "$HOME/.cache" "$tmp/saved-cache"
touch "$HOME/.cache"
for round in 1 2; do
  lookup Quartz | check "lookup with unavailable cache ($round)" "$context | contains(\"quartz.md\")"
done
invoke herdr-nudge SessionStart | check "outside Herdr" "$empty"
invoke kata-entry SessionStart | check "kata entry" "$context | contains(\"<kata-mode \")"
root_conversation=parent invoke kata-entry SessionStart | check "kata entry skips a delegated child" "$empty"
HC_TERMINAL_ID=test invoke herdr-nudge SessionStart | check "inside Herdr" "$context | contains(\"<herdr-context>\")"

rm "$HOME/.agent-shared/hooks" "$HOME/.cache"
mkdir "$HOME/.agent-shared/hooks"
for entry in lib skill-check-note.sh; do
  ln -s "$repo/agent-shared/hooks/$entry" "$HOME/.agent-shared/hooks/$entry"
done
cat >"$HOME/.agent-shared/hooks/inject-memory.sh" <<'HOOK'
echo called >>"$HOME/calls"
exit "$HOOK_STATUS"
HOOK
export HOOK_STATUS=2
lookup silent | check "failure without stderr still explains termination" \
  '.terminationBehavior == "terminate" and (.injectSteps[0].errorMessage.userMessage | length > 0)'
export HOOK_STATUS=0
lookup silent | check "empty successful lookup still delivers the reminder" "$context | contains(\"SKILL.md\")"
lookup silent | check "repeat after empty success" "$empty"
[ "$(wc -l <"$HOME/calls")" -eq 2 ]
echo "ok: empty success is cached, silent failure is retried"
SKILL_CHECK_NOTE=off lookup quiet | check "empty success without reminder" "$empty"
echo 'echo "readback notice"' >"$HOME/.agent-shared/hooks/outward-write-readback.sh"
capture example | check "plain text is queued silently" "$empty"
emit | check "plain text is delivered" "$context == \"readback notice\""
emit | check "plain text is delivered only once" "$empty"
