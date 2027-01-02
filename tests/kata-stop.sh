#!/usr/bin/env bash
set -eu
unset AGENT_DELEGATED_SESSION T3CODE_THREAD_ID
root=$(cd "$(dirname "$0")/.." && pwd -P)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export HOME="$work" TASK_MONITOR_STATE_DIR="$work/state" KATA_EVENTS="$work/events.jsonl"
export CODEX_HOME="$work/codex"
mkdir "$work/bin"
cp -P "$root/agent-shared/bin/kata-record.py" "$work/bin/"
cp -R "$root/agent-shared/hooks" "$work/"
record() { python3 "$work/bin/kata-record.py" --json "$1" >/dev/null; }
stop() {
  jq -cn --arg sid "$2" '{session_id:$sid,hook_event_name:"Stop",background_tasks:[]}' |
    bash "$work/hooks/task-monitor.sh" "$1" stop
}
record '{"harness":"codex","session_id":"test","run_id":"old","playbook":"feature","status":"running","required_checks":["legacy"]}'
test -z "$(stop codex test)"
test -z "$(stop claude test)"
for agent in agy opencode; do
  test -z "$(echo '{"session_id":"test"}' | bash "$work/hooks/task-monitor.sh" "$agent" pending)"
done
KATA_VERSION=legacy KATA_UPSTREAM_COMMIT=legacy record '{"harness":"codex","session_id":"test","run_id":"switch","playbook":"kata","status":"running","required_checks":["startup","collect"]}'
jq -es '.[-1] | .run_id=="switch" and (has("kata_version") | not) and (has("upstream_commit") | not)' "$KATA_EVENTS"
record '{"session_id":"other","run_id":"question","playbook":"investigation","status":"running"}'
out=$(stop codex other)
test -z "$out"
recoverable() { python3 "$work/bin/kata-record.py" --recoverable "$1"; }
recoverable other | jq -es '.[0].run_id=="question"'
record '{"run_id":"question","status":"blocked"}'
out=$(recoverable other)
test -z "$out"
record '{"session_id":"other","run_id":"question-child","parent_run_id":"question","status":"running"}'
out=$(recoverable other)
test -z "$out"
recoverable test | jq -es '.[0].run_id=="switch"'
(umask 077; mkdir "$work/agent-recover-test")
export AGENT_RECOVERY_HOME="$HOME"
export AGENT_RECOVERY_FILE="$work/agent-recover-test/session"
for cli in claude codex antigravity opencode; do
  printf '{"session_id":"%s"}' "$cli" | bash "$root/agent-shared/hooks/kata-entry.sh" "$cli" > /dev/null
  test "$(cat "$AGENT_RECOVERY_FILE")" = "$cli"
  echo '{"session_id":"child","agent_id":"worker"}' | bash "$root/agent-shared/hooks/kata-entry.sh" "$cli" >/dev/null
  test "$(cat "$AGENT_RECOVERY_FILE")" = "$cli"
done
echo '{"session_id":"resumed","source":"resume"}' | bash "$root/agent-shared/hooks/inject-memory.sh" >/dev/null
test "$(cat "$AGENT_RECOVERY_FILE")" = resumed
mkdir "$work/isolated"
echo '{"session_id":"test-session"}' | HOME="$work/isolated" bash "$root/agent-shared/hooks/inject-memory.sh" >/dev/null
test "$(cat "$AGENT_RECOVERY_FILE")" = resumed
unset AGENT_RECOVERY_FILE AGENT_RECOVERY_HOME
record '{"session_id":"waiting","harness":"codex","run_id":"waiting","playbook":"kata","status":"running","required_checks":["input"]}'
record '{"run_id":"waiting","playbook":"kata","status":"blocked"}'
stop codex waiting | jq -es '.[0].decision=="block"'
out=$(stop codex waiting)
test -z "$out"
echo '{"session_id":"waiting"}' | bash "$root/agent-shared/hooks/skill-check-note.sh" codex >/dev/null
stop codex waiting | jq -es '.[0].decision=="block"'
stop codex test | jq -e -s 'length==1 and .[0].decision=="block" and (.[0].reason | contains("collect"))'
for agent in agy opencode; do
  echo '{"session_id":"test"}' | bash "$work/hooks/task-monitor.sh" "$agent" pending | grep -q collect
done
printf 'startup ok\n' > "$work/start"
printf 'collect ok\n' > "$work/collect"
event=$(jq -cn --arg f "$work/start" '{session_id:"test",run_id:"switch",status:"done",acceptance:"pass",tests:{status:"pass"},checks:{startup:{status:"pass",exit_code:0,evidence:$f}}}')
record "$event"
stop codex test | jq -es '.[0].decision=="block" and (.[0].reason | contains("collect"))'
rc=0
stop claude test 2>"$work/message" || rc=$?
test "$rc" = 2
grep -q collect "$work/message"
mkdir -p "$CODEX_HOME/sessions"
log="$CODEX_HOME/sessions/rollout-fixture-test.jsonl"
echo '{"type":"session_meta","payload":{"id":"test"}}' > "$log"
for item in startup collect; do
  jq -cn --arg item "$item" '{type:"event_msg",timestamp:now,payload:{type:"item_completed",item:{type:"CommandExecution",status:"completed",exit_code:0,command:[$item],aggregated_output:"verified"}}}' >> "$log"
done
record "$(jq -c --arg file "$log" --arg t "$work/collect" '.checks.startup={status:"pass",line:2,evidence:$file,targets:[.checks.startup.evidence]} | .checks.collect={status:"pass",line:3,evidence:$file,targets:[$t]}' <<<"$event")"
out=$(stop codex test)
test -z "$out"
out=$(stop claude test)
test -z "$out"
out=$(recoverable test)
test -z "$out"
echo "PASS"
