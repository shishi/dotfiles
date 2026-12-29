#!/usr/bin/env bash
# finish が指定 path だけを publish し、成功・失敗のどちらでも lock を解放する契約を検証する。
set -u
# 実行したエージェントの印を消す。個人の git 設定の hook がエージェントの commit として検査しないようにする。
unset CLAUDECODE CODEX_THREAD_ID ANTIGRAVITY_AGENT ANTIGRAVITY_CONVERSATION_ID

case "$(uname -s)" in
  MINGW* | MSYS*) export MSYS=winsymlinks:nativestrict ;;
esac

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
HELPER="$REPO/agent-shared/bin/memory-write-finish.sh"
LOCK_HELPER="$REPO/agent-shared/bin/memory-write-lock.sh"
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok: $1"; }
ng() { FAIL=$((FAIL + 1)); echo "NG: $1"; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/memory-write-finish.XXXXXX")" || exit 1
TMP="$(cd "$TMP" && pwd -P)" || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
export HOME="$TMP/isolated-home" USERPROFILE="$TMP/isolated-home"
mkdir -p "$HOME" || exit 1

git_commit() {
  git -C "$1" -c user.name=test -c user.email=test@example.invalid \
    -c commit.gpgsign=false commit -qm "$2"
}

make_fixture() {
  local name="$1"
  ORIGIN="$TMP/$name-origin.git"
  SEED="$TMP/$name-seed"
  CLONE="$TMP/$name"
  LINK="$TMP/$name-link"
  git init -q -b main "$SEED" \
    && printf '# Index\n' >"$SEED/MEMORY.md" \
    && printf '# Core\n' >"$SEED/CORE.md" \
    && git -C "$SEED" add MEMORY.md CORE.md \
    && git_commit "$SEED" init \
    && git init -q --bare -b main "$ORIGIN" \
    && git -C "$SEED" push -q "$ORIGIN" main \
    && git clone -q "$ORIGIN" "$CLONE" \
    && git -C "$CLONE" config user.name test \
    && git -C "$CLONE" config user.email test@example.invalid \
    && git -C "$CLONE" config commit.gpgsign false \
    && ln -s "$CLONE" "$LINK"
}

make_fixture happy || exit 1
printf '\n- durable rule\n' >>"$CLONE/CORE.md"
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$LINK" "$handle" \
  "memory: capture durable rule" CORE.md >"$TMP/happy.out" 2>"$TMP/happy.err"
status=$?
paths="$(git -C "$CLONE" diff-tree --no-commit-id --name-only -r HEAD)"
if [ "$status" -eq 0 ] && [ "$paths" = CORE.md ] \
  && [ "$(git -C "$CLONE" rev-parse HEAD)" = "$(git -C "$ORIGIN" rev-parse main)" ] \
  && [ ! -e "$CLONE/.git/memory-write.lock" ]; then
  ok "success publishes only the named path and releases the lock"
else
  ng "success publishes only the named path and releases the lock"
fi

make_fixture unexpected || exit 1
printf '\n- durable rule\n' >>"$CLONE/CORE.md"
printf 'unrelated\n' >"$CLONE/scratch.txt"
before="$(git -C "$CLONE" rev-parse HEAD)"
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$LINK" "$handle" \
  "memory: capture durable rule" CORE.md >"$TMP/unexpected.out" 2>"$TMP/unexpected.err"
status=$?
if [ "$status" -ne 0 ] && [ "$(git -C "$CLONE" rev-parse HEAD)" = "$before" ] \
  && [ ! -e "$CLONE/.git/memory-write.lock" ]; then
  ok "unexpected changes abort before commit and release the lock"
else
  ng "unexpected changes abort before commit and release the lock"
fi

make_patch() {
  base="$(git -C "$CLONE" rev-parse HEAD)"
  patch="$TMP/$(basename "$CLONE").patch"
  printf '\n- prepared durable rule\n' >>"$SEED/CORE.md"
  git -C "$SEED" diff --binary HEAD -- CORE.md >"$patch"
}

make_fixture prepared || exit 1
make_patch
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: capture prepared rule" CORE.md >"$TMP/prepared.out" 2>"$TMP/prepared.err"
status=$?
if [ "$status" -eq 0 ] \
  && git -C "$ORIGIN" show main:CORE.md | grep -q 'prepared durable rule' \
  && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "a prepared patch is published and released within one helper call"
else
  ng "a prepared patch is published and released within one helper call"
fi

make_fixture delete_add || exit 1
base="$(git -C "$CLONE" rev-parse HEAD)"
patch="$TMP/delete-add.patch"
rm "$SEED/CORE.md"
printf '# Replacement\n' >"$SEED/replacement.md"
git -C "$SEED" add -- CORE.md replacement.md
git -C "$SEED" diff --cached --binary HEAD >"$patch"
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: replace obsolete topic" CORE.md replacement.md >"$TMP/delete-add.out" 2>"$TMP/delete-add.err"
status=$?
if [ "$status" -eq 0 ] && [ ! -e "$CLONE/CORE.md" ] \
  && [ -f "$CLONE/replacement.md" ] \
  && git -C "$ORIGIN" show main:replacement.md | grep -q '# Replacement' \
  && ! git -C "$ORIGIN" cat-file -e main:CORE.md 2>/dev/null \
  && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "a patch can delete an obsolete topic and publish its replacement"
else
  ng "a patch can delete an obsolete topic and publish its replacement"
fi

make_fixture moved_topic || exit 1
base="$(git -C "$CLONE" rev-parse HEAD)"
mv "$SEED/CORE.md" "$SEED/TOPIC.md"
git -C "$SEED" add -N TOPIC.md
patch="$TMP/moved-topic.patch"
git -C "$SEED" diff --binary --no-renames HEAD -- CORE.md TOPIC.md >"$patch"
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: move topic without losing content" CORE.md TOPIC.md >"$TMP/moved.out" 2>"$TMP/moved.err"
status=$?
if [ "$status" -eq 0 ] \
  && ! git -C "$ORIGIN" cat-file -e main:CORE.md 2>/dev/null \
  && git -C "$ORIGIN" show main:TOPIC.md | cmp -s - "$SEED/TOPIC.md" \
  && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "explicit delete-and-add paths can preserve the complete moved topic"
else
  ng "explicit delete-and-add paths can preserve the complete moved topic"
fi

make_fixture stale || exit 1
make_patch
printf '\n- concurrent change\n' >>"$SEED/MEMORY.md"
git -C "$SEED" add MEMORY.md && git_commit "$SEED" concurrent
git -C "$SEED" push -q "$ORIGIN" main
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: capture prepared rule" CORE.md >"$TMP/stale.out" 2>"$TMP/stale.err"
status=$?
if [ "$status" -ne 0 ] && grep -q 'base commit changed' "$TMP/stale.err" \
  && ! grep -q 'prepared durable rule' "$CLONE/CORE.md" \
  && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "a draft based on an older commit is rejected after sync and releases its lock"
else
  ng "a draft based on an older commit is rejected after sync and releases its lock"
fi

make_fixture interrupted || exit 1
make_patch
mkdir "$TMP/bin"
export MEMORY_TEST_REAL_GIT
MEMORY_TEST_REAL_GIT=$(command -v git)
cat >"$TMP/bin/git" <<'EOF'
#!/usr/bin/env bash
if [ "${3:-}" = commit ]; then
  kill -TERM "$PPID"
  exit 143
fi
exec "$MEMORY_TEST_REAL_GIT" "$@"
EOF
chmod +x "$TMP/bin/git"
PATH="$TMP/bin:$PATH" AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: capture prepared rule" CORE.md >"$TMP/interrupted.out" 2>"$TMP/interrupted.err"
status=$?
if [ "$status" -eq 143 ] && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(find "$CLONE/.git/memory-write-state" -mindepth 1 -print 2>/dev/null)" ] \
  && grep -q 'prepared durable rule' "$CLONE/CORE.md" \
  && ! git -C "$ORIGIN" show main:CORE.md | grep -q 'prepared durable rule'; then
  ok "interruption after apply releases the lock and preserves the unpublished draft"
else
  ng "interruption after apply releases the lock and preserves the unpublished draft"
fi

make_fixture interrupted_preflight || exit 1
make_patch
cat >"$TMP/bin/git" <<'EOF'
#!/usr/bin/env bash
if [ "${3:-}" = pull ]; then
  kill -TERM "$MEMORY_TEST_FINISH_PID"
fi
exec "$MEMORY_TEST_REAL_GIT" "$@"
EOF
PATH="$TMP/bin:$PATH" AGENT_MEMORY_DIR="$CLONE" bash -c \
  'export MEMORY_TEST_FINISH_PID=$$; exec bash "$@"' _ \
  "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: interrupted preflight" CORE.md >"$TMP/interrupted_preflight.out" 2>"$TMP/interrupted_preflight.err"
status=$?
if [ "$status" -eq 143 ] && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(find "$CLONE/.git/memory-write-state" -mindepth 1 -print 2>/dev/null)" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "TERM while preflight owns the lock leaves no transferred handle or lock"
else
  ng "TERM while preflight owns the lock leaves no transferred handle or lock"
fi

make_fixture interrupted_acquire || exit 1
make_patch
cat >"$TMP/bin/git" <<'EOF'
#!/usr/bin/env bash
exec "$MEMORY_TEST_REAL_GIT" "$@"
EOF
export MEMORY_TEST_REAL_MKDIR
MEMORY_TEST_REAL_MKDIR=$(command -v mkdir)
cat >"$TMP/bin/mkdir" <<'EOF'
#!/usr/bin/env bash
"$MEMORY_TEST_REAL_MKDIR" "$@" || exit $?
case "${1:-}" in
  */memory-write.lock) kill -TERM "$MEMORY_TEST_FINISH_PID" ;;
esac
EOF
chmod +x "$TMP/bin/mkdir"
PATH="$TMP/bin:$PATH" AGENT_MEMORY_DIR="$CLONE" bash -c \
  'export MEMORY_TEST_FINISH_PID=$$; exec bash "$@"' _ \
  "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: interrupted acquisition" CORE.md >"$TMP/interrupted_acquire.out" 2>"$TMP/interrupted_acquire.err"
status=$?
if [ "$status" -eq 143 ] && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(find "$CLONE/.git/memory-write-state" -mindepth 1 -print 2>/dev/null)" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "TERM during low-level acquisition releases the eventually transferred lock"
else
  ng "TERM during low-level acquisition releases the eventually transferred lock"
fi
rm "$TMP/bin/mkdir"

make_fixture invalidpatch || exit 1
make_patch
printf 'not a patch\n' >"$patch"
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: invalid patch" CORE.md >"$TMP/invalidpatch.out" 2>"$TMP/invalidpatch.err"
status=$?
if [ "$status" -ne 0 ] && grep -q 'memory patch could not be applied' "$TMP/invalidpatch.err" \
  && [ "$(git -C "$CLONE" rev-parse HEAD)" = "$base" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ] \
  && [ ! -e "$CLONE/.git/memory-write.lock" ]; then
  ok "an invalid patch leaves the repo unchanged and releases its lock"
else
  ng "an invalid patch leaves the repo unchanged and releases its lock"
fi

make_fixture extra_patch_path || exit 1
make_patch
printf '\n- unexpected edit\n' >>"$SEED/MEMORY.md"
git -C "$SEED" diff --binary HEAD >"$patch"
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: patch exceeds named paths" CORE.md >"$TMP/extra.out" 2>"$TMP/extra.err"
status=$?
if [ "$status" -ne 0 ] && grep -q 'unexpected patch path' "$TMP/extra.err" \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ] \
  && [ ! -e "$CLONE/.git/memory-write.lock" ]; then
  ok "patch paths are checked before applying any edits"
else
  ng "patch paths are checked before applying any edits"
fi

make_fixture concurrent || exit 1
make_patch
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" --patch "$LINK" "$base" "$patch" \
  "memory: concurrent patch" CORE.md >"$TMP/concurrent.out" 2>"$TMP/concurrent.err"
status=$?
if [ "$status" -ne 0 ] && [ -d "$handle" ] \
  && [ -d "$CLONE/.git/memory-write.lock" ] \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "a prepared patch preserves an existing writer's lock and repo"
else
  ng "a prepared patch preserves an existing writer's lock and repo"
fi
bash "$LOCK_HELPER" release "$handle" || exit 1

for failure in commit push; do
  make_fixture "failed_$failure" || exit 1
  make_patch
  cat >"$TMP/bin/git" <<'EOF'
#!/usr/bin/env bash
if [ "${3:-}" = "$MEMORY_TEST_FAIL_COMMAND" ]; then
  exit 1
fi
exec "$MEMORY_TEST_REAL_GIT" "$@"
EOF
  PATH="$TMP/bin:$PATH" MEMORY_TEST_FAIL_COMMAND="$failure" AGENT_MEMORY_DIR="$CLONE" \
    bash "$HELPER" --patch "$LINK" "$base" "$patch" \
    "memory: interrupted publication" CORE.md >"$TMP/$failure.out" 2>"$TMP/$failure.err"
  status=$?
  if [ "$status" -ne 0 ] && grep -q "memory $failure failed" "$TMP/$failure.err" \
    && [ ! -e "$CLONE/.git/memory-write.lock" ] \
    && [ -z "$(find "$CLONE/.git/memory-write-state" -mindepth 1 -print 2>/dev/null)" ] \
    && grep -q 'prepared durable rule' "$CLONE/CORE.md" \
    && [ "$(git -C "$ORIGIN" rev-parse main)" = "$base" ]; then
    ok "$failure failure releases the lock and keeps unpublished work recoverable"
  else
    ng "$failure failure releases the lock and keeps unpublished work recoverable"
  fi
done

make_fixture missingpaths || exit 1
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$LINK" "$handle" \
  "memory: missing paths" >"$TMP/missingpaths.out" 2>"$TMP/missingpaths.err"
status=$?
if [ "$status" -eq 2 ] && [ ! -e "$CLONE/.git/memory-write.lock" ]; then
  ok "invalid finish arguments still release a verified owning handle"
else
  ng "invalid finish arguments still release a verified owning handle"
fi

make_fixture missinglink || exit 1
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$TMP/nonexistent-link" "$handle" \
  "memory: missing link" CORE.md >"$TMP/missinglink.out" 2>"$TMP/missinglink.err"
status=$?
if [ "$status" -ne 0 ] && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ ! -e "$handle" ]; then
  ok "an inaccessible link still releases the canonical repo's owning handle"
else
  ng "an inaccessible link still releases the canonical repo's owning handle"
fi

make_fixture interrupted_resolve || exit 1
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
export MEMORY_TEST_REAL_BASH
MEMORY_TEST_REAL_BASH=$(command -v bash)
printf '#!%s\n' "$MEMORY_TEST_REAL_BASH" >"$TMP/bin/bash"
cat >>"$TMP/bin/bash" <<'EOF'
case "${1:-}" in
  */resolve-memory-dir.sh) kill -TERM "$PPID" ;;
esac
exec "$MEMORY_TEST_REAL_BASH" "$@"
EOF
chmod +x "$TMP/bin/bash"
PATH="$TMP/bin:$PATH" AGENT_MEMORY_DIR="$CLONE" "$MEMORY_TEST_REAL_BASH" "$HELPER" \
  "$LINK" "$handle" "memory: interrupted resolution" CORE.md \
  >"$TMP/interrupted_resolve.out" 2>"$TMP/interrupted_resolve.err"
status=$?
rm "$TMP/bin/bash"
if [ "$status" -eq 143 ] && [ ! -e "$CLONE/.git/memory-write.lock" ] \
  && [ ! -e "$handle" ]; then
  ok "TERM during canonical resolution releases the received owning handle"
else
  ng "TERM during canonical resolution releases the received owning handle"
fi

make_fixture foreign_owner || exit 1
foreign_repo="$CLONE"
foreign_handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
make_fixture foreign_target || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$LINK" "$foreign_handle" \
  "memory: foreign owner" CORE.md >"$TMP/foreign.out" 2>"$TMP/foreign.err"
status=$?
if [ "$status" -ne 0 ] && [ -e "$foreign_repo/.git/memory-write.lock" ] \
  && [ -d "$foreign_handle" ] && [ -z "$(git -C "$CLONE" status --porcelain)" ]; then
  ok "a valid handle from another repo remains untouched"
else
  ng "a valid handle from another repo remains untouched"
fi
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$TMP/nonexistent-link" "$foreign_handle" \
  "memory: foreign owner and bad link" CORE.md >"$TMP/foreign-link.out" 2>"$TMP/foreign-link.err"
status=$?
if [ "$status" -ne 0 ] && [ -e "$foreign_repo/.git/memory-write.lock" ] \
  && [ -d "$foreign_handle" ]; then
  ok "early link failure cannot release another repo's valid handle"
else
  ng "early link failure cannot release another repo's valid handle"
fi
bash "$LOCK_HELPER" release "$foreign_handle" || exit 1

make_fixture wronghandle || exit 1
printf '\n- must remain unpublished\n' >>"$CLONE/CORE.md"
before="$(git -C "$CLONE" rev-parse HEAD)"
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
AGENT_MEMORY_DIR="$CLONE" bash "$HELPER" "$LINK" "$TMP/missing-handle" \
  "memory: invalid owner" CORE.md >"$TMP/wronghandle.out" 2>"$TMP/wronghandle.err"
status=$?
if [ "$status" -ne 0 ] && [ "$(git -C "$CLONE" rev-parse HEAD)" = "$before" ] \
  && [ -d "$handle" ] && [ -d "$CLONE/.git/memory-write.lock" ]; then
  ok "an invalid handle cannot publish changes owned by another writer"
else
  ng "an invalid handle cannot publish changes owned by another writer"
fi
bash "$LOCK_HELPER" release "$handle" || exit 1

# memory-write-queue.sh は保存を job に積んで直ちに返り、切り離した worker が commit・push する。
QUEUE="$REPO/agent-shared/bin/memory-write-queue.sh"
# 条件が成り立つまで待ち、上限で失敗させる。
wait_until() { # $1=上限秒 $2...=条件のコマンド
  local limit=$1 waited=0
  shift
  until "$@"; do
    [ "$waited" -ge $((limit * 10)) ] && return 1
    sleep 0.1
    waited=$((waited + 1))
  done
}
origin_has() { git -C "$ORIGIN" show "main:${2:-CORE.md}" 2>/dev/null | grep -q "$1"; }
jobs_drained() {
  [ -z "$(find "$CLONE/.git/memory-write-jobs" -mindepth 1 -maxdepth 1 2>/dev/null)" ] \
    && [ ! -e "$CLONE/.git/memory-write-jobs.lock" ] && [ ! -e "$CLONE/.git/memory-write.lock" ]
}
failed_job() { [ -n "$(ls -A "$CLONE/.git/memory-write-failed" 2>/dev/null)" ]; }
slow_push() { printf '#!/usr/bin/env bash\nsleep %s\n' "$1" >"$ORIGIN/hooks/pre-receive"; chmod +x "$ORIGIN/hooks/pre-receive"; }
# push を release ができるまで止める。検査が途中で終わってもフックが残り続けないよう、上限を付ける。
gate_push() {
  printf '#!/usr/bin/env bash\necho $$ >started\nfor _ in $(seq 1200); do [ -e release ] && break; sleep 0.1; done\n' \
    >"$ORIGIN/hooks/pre-receive"
  chmod +x "$ORIGIN/hooks/pre-receive"
}
hook_ended() { ! kill -0 "$(cat "$ORIGIN/started")" 2>/dev/null; }
# 止めた保存は、後から通信が進んでも公開されない。
hung_push_stopped() { # $1=保存するはずだった内容
  [ -s "$ORIGIN/started" ] && touch "$ORIGIN/release" && wait_until 30 hook_ended && sleep 2 && ! origin_has "$1"
}
hung_state() {
  ls -la "$ORIGIN/started" "$CLONE/.git/memory-write-jobs" "$CLONE/.git/memory-write-failed"
  cat "$CLONE/.git/memory-write-worker.log" "$CLONE/.git/memory-write-failed"/*/log
}
# job が push に達してから上限が来る長さ。プロセスの起動が遅い環境では、並列実行中に push まで 40 秒を超えることがある。
case "$(uname -s)" in
  Linux) hung_limit=5 ;;
  Darwin) hung_limit=45 ;;
  *) hung_limit=90 ;;
esac
seed_patch() { # $1=CORE.md に追記する行 $2=出力先。$SEED の HEAD を基準にする
  git -C "$SEED" checkout -q -- CORE.md
  printf '\n- %s\n' "$1" >>"$SEED/CORE.md"
  git -C "$SEED" diff --binary HEAD -- CORE.md >"$2"
  git -C "$SEED" checkout -q -- CORE.md
}
queue_patch() { # $1=patch $2...=path
  local patch=$1
  shift
  AGENT_MEMORY_DIR="$CLONE" bash "$QUEUE" patch "$LINK" "$base" "$patch" "memory: queued" "$@"
}

make_fixture async_slow || exit 1
gate_push
# push や裏の処理を待つと、release ができる前には返らない。
release="$ORIGIN/release"
(exec >/dev/null 2>&1; sleep 60; touch "$release") &
release_timer=$!
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "async durable rule" "$TMP/async.patch"
mark="$(AGENT_MEMORY_DIR="$CLONE" bash "$QUEUE" pending "durable rule")"
# 裏の処理が呼出元の pipe を持ち続けないことも、出力を pipe で受けて確かめる。
started_at=$SECONDS
queue_out="$(AGENT_MEMORY_DIR="$CLONE" bash "$QUEUE" patch --pending "$mark" "$LINK" "$base" "$TMP/async.patch" \
  "memory: capture async rule" CORE.md 2>&1)"
status=$?
elapsed=$((SECONDS - started_at))
# 通常は 2 秒以内に返る。並列実行で遅れる分を見て、利用者を待たせる変更だけを落とす。
if [ "$status" -eq 0 ] && [ "$elapsed" -le 10 ] && [ ! -e "$release" ] && ! origin_has "async durable rule" && [ ! -e "$mark" ]; then
  ok "queueing returns before the slow push finishes"
else
  ng "queueing returns before the slow push finishes (status=$status elapsed=$elapsed $queue_out)"
fi
kill "$release_timer" 2>/dev/null
touch "$release"
if wait_until 30 origin_has "async durable rule" && wait_until 10 jobs_drained \
  && [ -z "$(git -C "$CLONE" status --porcelain)" ] && ! failed_job; then
  ok "the detached worker publishes the patch and leaves no job or lock"
else
  ng "the detached worker publishes the patch and leaves no job or lock"
fi

make_fixture async_queue || exit 1
slow_push 1
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "first queued" "$TMP/queue1.patch"
printf '# Topic\n' >"$SEED/TOPIC.md"
git -C "$SEED" add -N TOPIC.md
git -C "$SEED" diff --binary HEAD -- TOPIC.md >"$TMP/queue2.patch"
git -C "$SEED" rm -q --cached TOPIC.md && rm "$SEED/TOPIC.md"
queue_patch "$TMP/queue1.patch" CORE.md >/dev/null 2>&1
s1=$?
# 手順どおり、次の保存は先の保存が終わるのを待ってから最新版で作る。
AGENT_MEMORY_DIR="$CLONE" bash "$QUEUE" wait-idle
s2=$?
base="$(git -C "$CLONE" rev-parse HEAD)"
queue_patch "$TMP/queue2.patch" TOPIC.md >/dev/null 2>&1
s3=$?
if [ "$s1" -eq 0 ] && [ "$s2" -eq 0 ] && [ "$s3" -eq 0 ] && wait_until 30 jobs_drained && ! failed_job \
  && origin_has "first queued" && origin_has "Topic" TOPIC.md; then
  ok "a save made after wait-idle is published after the earlier one"
else
  ng "a save made after wait-idle is published after the earlier one"
fi

make_fixture async_foreground || exit 1
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "after foreground writer" "$TMP/fg.patch"
handle="$(bash "$LOCK_HELPER" acquire "$CLONE")" || exit 1
queue_patch "$TMP/fg.patch" CORE.md >/dev/null 2>&1
sleep 2
if ! origin_has "after foreground writer" && ! failed_job; then
  bash "$LOCK_HELPER" release "$handle" || exit 1
  if wait_until 30 origin_has "after foreground writer" && wait_until 10 jobs_drained && ! failed_job; then
    ok "the worker waits for a foreground writer's lock and then publishes"
  else
    ng "the worker waits for a foreground writer's lock and then publishes"
  fi
else
  bash "$LOCK_HELPER" release "$handle"
  ng "the worker waits for a foreground writer's lock and then publishes"
fi

make_fixture async_foreign || exit 1
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "stale judgement" "$TMP/foreign.patch"
other="$TMP/async_foreign-other"
git clone -q "$ORIGIN" "$other"
printf '# Other\n' >"$other/OTHER.md"
git -C "$other" add OTHER.md && git_commit "$other" other && git -C "$other" push -q origin main
queue_patch "$TMP/foreign.patch" CORE.md >/dev/null 2>&1
if wait_until 30 failed_job && ! origin_has "stale judgement" \
  && grep -q 'base commit changed' "$(ls -d "$CLONE/.git/memory-write-failed"/* | head -n 1)/log"; then
  ok "a patch is not replayed over another terminal's change"
else
  ng "a patch is not replayed over another terminal's change"
fi

make_fixture async_noop_decision || exit 1
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "stale after noop" "$TMP/noop.patch"
other="$TMP/async_noop-other"
git clone -q "$ORIGIN" "$other"
printf '# Other\n' >"$other/OTHER.md"
git -C "$other" add OTHER.md && git_commit "$other" other && git -C "$other" push -q origin main
# 変更の無い decision の job が、同期で取り込んだ別端末の commit を自分の公開分として記録しないこと。
AGENT_MEMORY_DIR="$CLONE" bash "$QUEUE" decision unset missing.key --scope global </dev/null >/dev/null 2>&1
queue_patch "$TMP/noop.patch" CORE.md >/dev/null 2>&1
if wait_until 30 failed_job && wait_until 10 jobs_drained && ! origin_has "stale after noop"; then
  ok "a no-op job does not let a later patch replay over another terminal's change"
else
  ng "a no-op job does not let a later patch replay over another terminal's change"
fi

make_fixture async_same_spot || exit 1
slow_push 1
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "first at end" "$TMP/spot1.patch"
seed_patch "second at end" "$TMP/spot2.patch"
queue_patch "$TMP/spot1.patch" CORE.md >/dev/null 2>&1
queue_patch "$TMP/spot2.patch" CORE.md >/dev/null 2>&1
if wait_until 30 jobs_drained && origin_has "first at end" && ! origin_has "second at end" \
  && failed_job && cmp -s "$TMP/spot2.patch" "$(ls -d "$CLONE/.git/memory-write-failed"/* | head -n 1)/patch"; then
  ok "a second save to the same spot from a stale base is kept for recovery, not lost"
else
  ng "a second save to the same spot from a stale base is kept for recovery, not lost"
fi

make_fixture async_hung || exit 1
gate_push
base="$(git -C "$CLONE" rev-parse HEAD)"
seed_patch "hung push" "$TMP/hung.patch"
MEMORY_WRITE_JOB_LIMIT=$hung_limit queue_patch "$TMP/hung.patch" CORE.md >/dev/null 2>&1
if wait_until $((hung_limit + 120)) failed_job && wait_until 10 jobs_drained && hung_push_stopped "hung push"; then
  ok "a hung push is stopped at the job limit and releases the locks"
else
  ng "a hung push is stopped at the job limit and releases the locks"
  hung_state
fi
touch "$ORIGIN/release"

make_fixture async_hung_decision || exit 1
gate_push
AGENT_MEMORY_DIR="$CLONE" MEMORY_WRITE_JOB_LIMIT=$hung_limit bash "$QUEUE" decision set hung.key --scope global \
  <<<"Hung value." >/dev/null 2>&1
if wait_until $((hung_limit + 120)) failed_job && wait_until 10 jobs_drained && hung_push_stopped "Hung value" \
  && [ "$(grep -c 'stopped after the time limit' "$(ls -d "$CLONE/.git/memory-write-failed"/* | head -n 1)/log")" -eq 1 ]; then
  ok "a hung push inside a decision job is stopped at the job limit and releases the locks"
else
  ng "a hung push inside a decision job is stopped at the job limit and releases the locks"
  hung_state
fi
touch "$ORIGIN/release"

make_fixture async_fail || exit 1
base="$(git -C "$CLONE" rev-parse HEAD)"
printf 'diff --git a/CORE.md b/CORE.md\n--- a/CORE.md\n+++ b/CORE.md\n@@ -1 +1 @@\n-# Missing\n+# Broken\n' >"$TMP/broken.patch"
queue_patch "$TMP/broken.patch" CORE.md >/dev/null 2>&1
# 警告は Git の返すパスを示す。Windows では /tmp ではなくドライブ名で始まる。
failed_dir="$(git -C "$CLONE" rev-parse --absolute-git-dir)/memory-write-failed"
if wait_until 30 failed_job && job="$(ls -d "$failed_dir"/* | head -n 1)" \
  && cmp -s "$TMP/broken.patch" "$job/patch" && grep -q 'could not be applied' "$job/log" \
  && wait_until 10 jobs_drained; then
  ok "a failed save keeps its patch and log for recovery and releases the locks"
else
  ng "a failed save keeps its patch and log for recovery and releases the locks"
fi
stale="$CLONE/.git/memory-write-jobs/.pending-0-0"
printf 'lost capture\n' >"$stale"
touch -t 202001010000 "$stale"
lookup_out="$(printf '{"prompt":"Core","session_id":"t"}' | bash "$REPO/agent-shared/hooks/inject-memory.sh" "$LINK" lookup 2>/dev/null)"
if context="$(printf '%s' "$lookup_out" | python3 -X utf8 -c 'import json, sys; print(json.load(sys.stdin)["hookSpecificOutput"]["additionalContext"])')" \
  && case "$context" in *"$failed_dir"*) true ;; *) false ;; esac \
  && case "$context" in *"10 分以上"*) true ;; *) false ;; esac; then
  ok "the next prompt carries failure and stale warnings inside valid hook JSON"
else
  ng "the next prompt carries failure and stale warnings inside valid hook JSON"
fi

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
