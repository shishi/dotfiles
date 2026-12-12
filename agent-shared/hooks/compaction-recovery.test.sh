#!/usr/bin/env bash
# compaction-recovery.sh が、エージェントごとの再開手順を出力し、常に正常終了することを確かめる。
# 使い方: bash agent-shared/hooks/compaction-recovery.test.sh
set -u
here=$(cd "$(dirname "$0")" && pwd)
hook="$here/compaction-recovery.sh"
repo=$(cd "$here/../.." && pwd)
fail=0

ok() { echo "ok   $1"; }
ng() { echo "FAIL $1"; fail=1; }

payload='{"session_id":"s1","hook_event_name":"SessionStart","source":"compact"}'

out=$(printf '%s' "$payload" | bash "$hook" claude); status=$?
[ "$status" -eq 0 ] && ok "claude: exit 0" || ng "claude: exit $status"
case "$out" in *TaskList*) ok "claude: TaskList を確認させる" ;; *) ng "claude: TaskList がない" ;; esac
case "$out" in *"計画 (plan)"*) ng "claude: Codex 用の文が混ざる" ;; *) ok "claude: Codex 用の文を含まない" ;; esac
case "$out" in *"承認を求め直さない"*) ok "claude: 再承認を求めない指示がある" ;; *) ng "claude: 再承認の指示がない" ;; esac

out=$(printf '%s' "$payload" | bash "$hook" codex); status=$?
[ "$status" -eq 0 ] && ok "codex: exit 0" || ng "codex: exit $status"
case "$out" in *"計画 (plan)"*) ok "codex: 計画を確認させる" ;; *) ng "codex: 計画の確認がない" ;; esac
case "$out" in *TaskList*) ng "codex: Claude Code 用の文が混ざる" ;; *) ok "codex: Claude Code 用の文を含まない" ;; esac

out=$(bash "$hook" claude </dev/null); status=$?
[ "$status" -eq 0 ] && [ -n "$out" ] && ok "標準入力が空でも出力して正常終了" || ng "標準入力が空のとき exit $status"

out=$(printf '%s' "$payload" | bash "$hook" opencode); status=$?
[ "$status" -eq 0 ] && ok "opencode: exit 0" || ng "opencode: exit $status"
case "$out" in *"現在のタスクの進捗を確認する"*) ok "opencode: タスクの進捗を確認させる" ;; *) ng "opencode: タスクの進捗の確認がない" ;; esac
case "$out" in *TaskList*) ng "opencode: Claude Code 用の文が混ざる" ;; *) ok "opencode: Claude Code 用の文を含まない" ;; esac
case "$out" in *"計画 (plan)"*) ng "opencode: Codex 用の文が混ざる" ;; *) ok "opencode: Codex 用の文を含まない" ;; esac
case "$out" in *"承認を求め直さない"*) ok "opencode: 再承認を求めない指示がある" ;; *) ng "opencode: 再承認の指示がない" ;; esac

out=$(printf '%s' "$payload" | bash "$hook"); status=$?
[ "$status" -ne 0 ] && [ -z "$out" ] && ok "引数なし: 出力なしで非ゼロ終了" || ng "引数なし: exit $status"

out=$(printf '%s' "$payload" | bash "$hook" unknown-agent); status=$?
[ "$status" -ne 0 ] && [ -z "$out" ] && ok "未知の名前: 出力なしで非ゼロ終了" || ng "未知の名前: exit $status"

# 登録: 両エージェントとも compact の SessionStart から呼ぶ
jq -e '.hooks.SessionStart[] | select(.matcher == "compact") | .hooks[] | select(.command == "bash ~/.agent-shared/hooks/compaction-recovery.sh claude")' \
  "$repo/claude/settings.json" >/dev/null && ok "Claude Code の登録" || ng "Claude Code の登録がない"
jq -e '.hooks.SessionStart[] | select(.matcher == "compact") | .hooks[] | select(.command == "bash ~/.agent-shared/hooks/compaction-recovery.sh codex")' \
  "$repo/codex/hooks.json" >/dev/null && ok "Codex の登録" || ng "Codex の登録がない"

exit "$fail"
