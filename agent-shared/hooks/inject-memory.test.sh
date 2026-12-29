#!/usr/bin/env bash
set -u

HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
HOOK="$HOOK_DIR/inject-memory.sh"
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok: $1"; }
ng() { FAIL=$((FAIL + 1)); echo "NG: $1"; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/inject-memory.XXXXXX")" || exit 1
TMP="$(cd "$TMP" && pwd -P)" || exit 1
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
export HOME="$TMP/isolated-home" USERPROFILE="$TMP/isolated-home"
mkdir -p "$HOME" || exit 1
if command -v cygpath >/dev/null 2>&1; then
  USERPROFILE=$(cygpath -w "$HOME") || exit 1
fi
DOCS="$TMP/agent-memory"
PROJECT_DIR="$TMP/dotfiles"
mkdir -p "$DOCS/projects" "$PROJECT_DIR"

umask 077
unset AGENT_HISTORY_DB AGENT_RECOVERY_FILE

secret_value="dummy-credential-value"
publish() {
  revision=$(python3 -B - "$HOOK_DIR/lib" "$1" "${2:-}" "$secret_value" <<'PYTHON'
import secrets
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import personal_memory as memory

source = Path(sys.argv[2])
files = {p.relative_to(source).as_posix(): p.read_text(encoding="utf-8") for p in source.rglob("*.md")}
revision = secrets.token_hex(20)
if not memory.active():
    memory.adopt(revision, files, lambda: None)
else:
    with memory.connect(write=True) as db:
        if sys.argv[3]:
            from unittest.mock import patch
            files[sys.argv[3]] += "\npassword = " + sys.argv[4] + "\n"
            with patch("memory_snapshot.scan"):
                memory.append(db, revision, files, "fixture")
        else:
            memory.append(db, revision, files, "fixture")
print(revision)
PYTHON
  ) || exit 1
  revision=${revision%$'\r'}
}

output=$(printf '{}' | bash "$HOOK" lookup)
if [ "$?" = 0 ] && [ -z "$output" ]; then
  ok "a development container without personal memory skips automatic lookup"
else
  ng "a development container without personal memory skips automatic lookup"
fi

printf '# Index\nINDEX_SENTINEL\n' >"$DOCS/MEMORY.md"
publish "$DOCS"
output=$(bash "$HOOK" lookup MEMORY.md CORE.md)
if [[ "$output" == *INDEX_SENTINEL* && "$output" == *CORE.md* && "$output" != *'path=\"CORE.md\"'* ]]; then
  ok "a missing optional document does not hide the index"
else
  ng "a missing optional document does not hide the index"
fi
printf '# Core\nCORE_SENTINEL\n' >"$DOCS/CORE.md"
printf '# Project\nPROJECT_SENTINEL\n' \
  >"$DOCS/projects/github.com-shishi-dotfiles.md"
publish "$DOCS"

git -C "$PROJECT_DIR" init -q
git -C "$PROJECT_DIR" remote add origin git@github.com:shishi/dotfiles.git
payload="$(printf '{\"cwd\":\"%s\"}' "$PROJECT_DIR")"
output="$(printf '%s' "$payload" | bash "$HOOK")"
if printf '%s' "$output" | grep -q '<personal-memory>' \
  && printf '%s' "$output" | grep -q INDEX_SENTINEL \
  && printf '%s' "$output" | grep -q CORE_SENTINEL \
  && printf '%s' "$output" | grep -q PROJECT_SENTINEL; then
  ok "healthy SQLite snapshot injects index, core, and selected project memory"
else
  ng "healthy SQLite snapshot injects index, core, and selected project memory"
fi

mkdir -p "$HOME/.codex/memory"
printf 'UNSAVED_DRAFT\n' >"$HOME/.codex/memory/MEMORY.md"
output=$(bash "$HOOK" "$HOME/.codex/memory" lookup MEMORY.md)
windows_output=$(bash "$HOOK" 'C:\fixture\.codex\memory' lookup MEMORY.md)
if [[ "$output" == *INDEX_SENTINEL* && "$output" != *UNSAVED_DRAFT* && "$windows_output" == "$output" ]]; then
  ok "the trusted Codex command ignores its directory argument"
else
  ng "the trusted Codex command ignores its directory argument"
fi

first_remote=github.com/office-name/project
second_remote=github.com/office/name-project
first_key=$(printf '%s' "$first_remote" | git -C "$PROJECT_DIR" hash-object --stdin)
second_key=$(printf '%s' "$second_remote" | git -C "$PROJECT_DIR" hash-object --stdin)
printf '# Project\nFIRST_REPOSITORY_MEMORY\n' >"$DOCS/projects/repo-$first_key.md"
printf '# Project\nSECOND_REPOSITORY_MEMORY\n' >"$DOCS/projects/repo-$second_key.md"
publish "$DOCS"
git -C "$PROJECT_DIR" remote set-url origin git@github.com:office-name/project.git
first_output=$(printf '%s' "$payload" | bash "$HOOK" project)
git -C "$PROJECT_DIR" remote set-url origin https://github.com/office/name-project.git
second_output=$(printf '%s' "$payload" | bash "$HOOK" project)
git -C "$PROJECT_DIR" remote set-url origin https://github.com/office-name/project.git
https_output=$(printf '%s' "$payload" | bash "$HOOK" project)
if [[ "$first_output" == *FIRST_REPOSITORY_MEMORY* && "$first_output" != *SECOND_REPOSITORY_MEMORY* \
   && "$second_output" == *SECOND_REPOSITORY_MEMORY* && "$second_output" != *FIRST_REPOSITORY_MEMORY* \
   && "$https_output" == *FIRST_REPOSITORY_MEMORY* ]]; then
  ok "remote identity distinguishes colliding names across SSH and HTTPS"
else
  ng "remote identity distinguishes colliding names across SSH and HTTPS"
fi
git -C "$PROJECT_DIR" remote set-url origin git@github.com:shishi/dotfiles.git
startup_revision=$revision
for startup_mode in startup core; do
  output="$(printf '%s' "$payload" | bash "$HOOK" "$startup_mode")"
  if printf '%s' "$output" | grep -qF "$startup_revision" \
    && printf '%s' "$output" | grep -q lookup \
    && ! printf '%s' "$output" | grep -q 'Read'; then
    ok "$startup_mode startup identifies the committed source and refers to checked lookup"
  else
    ng "$startup_mode startup identifies the committed source and refers to checked lookup"
  fi
done

legacy_first="$DOCS/projects/github.com-team-name-repo.md"
printf '%s\n' '---' 'repository: github.com/team-name/repo' '---' 'LEGACY_OWNER_SENTINEL' >"$legacy_first"
publish "$DOCS"
git -C "$PROJECT_DIR" remote set-url origin https://github.com/team/name-repo.git
unrelated=$(printf '%s' "$payload" | bash "$HOOK" project)
git -C "$PROJECT_DIR" remote set-url origin ssh://git@github.com:22/team-name/repo.git
related=$(printf '%s' "$payload" | bash "$HOOK" project)
if [[ "$unrelated" != *LEGACY_OWNER_SENTINEL* && "$related" == *LEGACY_OWNER_SENTINEL* ]]; then
  ok "an explicitly identified legacy memory only applies to its own repository"
else
  ng "an explicitly identified legacy memory only applies to its own repository"
fi
git -C "$PROJECT_DIR" remote set-url origin https://github.com/TEAM-NAME/REPO.git
case_alias=$(printf '%s' "$payload" | bash "$HOOK" project)
if [[ "$case_alias" == *LEGACY_OWNER_SENTINEL* ]]; then
  ok "a GitHub case variant reads the same committed project memory"
else
  ng "a GitHub case variant reads the same committed project memory"
fi

git -C "$PROJECT_DIR" remote set-url origin https://github.com/TEAM/NAME-REPO.git
case_collision=$(printf '%s' "$payload" | bash "$HOOK" project)
if [[ "$case_collision" != *LEGACY_OWNER_SENTINEL* ]]; then
  ok "a case variant of another GitHub project does not read a matching slug"
else
  ng "a case variant of another GitHub project does not read a matching slug"
fi
git -C "$PROJECT_DIR" remote set-url origin https://github.com/Example-Org/Empty-Repo.git
unassigned_mixed=$(printf '%s' "$payload" | bash "$HOOK" project | grep '^現在のプロジェクト slug:')
git -C "$PROJECT_DIR" remote set-url origin git@github.com:example-org/empty-repo.git
unassigned_lower=$(printf '%s' "$payload" | bash "$HOOK" project | grep '^現在のプロジェクト slug:')
if [[ -n "$unassigned_lower" && "$unassigned_mixed" == "$unassigned_lower" ]]; then
  ok "GitHub case variants share an identity before a project memory exists"
else
  ng "GitHub case variants share an identity before a project memory exists"
fi
lower_hash=$(printf %s github.com/old-hash/repo | git -C "$PROJECT_DIR" hash-object --stdin)
printf 'LOWER_HASH_SENTINEL\n' > "$DOCS/projects/repo-$lower_hash.md"
publish "$DOCS"
git -C "$PROJECT_DIR" remote set-url origin https://github.com/OLD-HASH/REPO.git
hashed_alias=$(printf '%s' "$payload" | bash "$HOOK" project)
if [[ "$hashed_alias" == *LOWER_HASH_SENTINEL* ]]; then
  ok "a GitHub case variant reads an existing lowercase hashed memory without metadata"
else
  ng "a GitHub case variant reads an existing lowercase hashed memory without metadata"
fi
git -C "$PROJECT_DIR" remote set-url origin git@github.com:shishi/dotfiles.git

identity_a="$TMP/no-origin-a"
identity_b="$TMP/no-origin-b"
git init -q "$identity_a"
git init -q "$identity_b"
anonymous_payload=$(jq -n --arg cwd "$identity_a" '{cwd:$cwd}')
anonymous=$(printf '%s' "$anonymous_payload" | bash "$HOOK" project)
if [[ "$anonymous" == *agentMemory.projectId* && "$anonymous" != *'現在のプロジェクト slug:'* ]]; then
  ok "an unidentified repository does not get a project slug from its directory"
else
  ng "an unidentified repository does not get a project slug from its directory"
fi
for local_repo in "$identity_a" "$identity_b"; do
  git -C "$local_repo" config --local agentMemory.projectId shared-fixture
done
first_local_slug=$(printf '%s' "$anonymous_payload" | bash "$HOOK" project | grep '^現在のプロジェクト slug:')
second_local_slug=$(jq -n --arg cwd "$identity_b" '{cwd:$cwd}' | bash "$HOOK" project | grep '^現在のプロジェクト slug:')
if [[ -n "$first_local_slug" && "$first_local_slug" == "$second_local_slug" ]]; then
  ok "a configured local project identity survives checkout path changes"
else
  ng "a configured local project identity survives checkout path changes"
fi

project_digest=$(python3 -c 'import hashlib; print(hashlib.sha256(b"blob 20\0local:shared-fixture").hexdigest())' | tr -d '\r')
printf '# Local project\nSHARED_PROJECT\n' >"$DOCS/projects/repo-$project_digest.md"
publish "$DOCS"
output=$(printf '%s' "$anonymous_payload" | bash "$HOOK" project)
if [[ "$output" == *SHARED_PROJECT* ]]; then
  ok "a project synced from a database using another hash format keeps its identity"
else
  ng "a project synced from a database using another hash format keeps its identity"
fi

git -C "$identity_a" config --local agentMemory.projectId github.com/team-name/repo
git -C "$identity_b" config --local agentMemory.projectId github.com/TEAM-NAME/REPO
first_named_output=$(printf '%s' "$anonymous_payload" | bash "$HOOK")
second_named_output=$(jq -n --arg cwd "$identity_b" '{cwd:$cwd}' | bash "$HOOK" project)
if [[ "$first_named_output" == *LEGACY_OWNER_SENTINEL* && "$second_named_output" == *LEGACY_OWNER_SENTINEL* ]]; then
  ok "an explicit remote identity selects existing memory in both startup paths without an origin"
else
  ng "an explicit remote identity selects existing memory in both startup paths without an origin"
fi

git -C "$identity_b" remote add origin https://github.com/team/name-repo.git
origin_output=$(jq -n --arg cwd "$identity_b" '{cwd:$cwd}' | bash "$HOOK" project)
git -C "$identity_a" config --local agentMemory.projectId github.com/team/name-repo
unrelated_named_output=$(printf '%s' "$anonymous_payload" | bash "$HOOK" project)
if [[ "$origin_output" != *LEGACY_OWNER_SENTINEL* && "$unrelated_named_output" != *LEGACY_OWNER_SENTINEL* ]]; then
  ok "an origin takes priority and an explicit identity does not select a colliding name"
else
  ng "an origin takes priority and an explicit identity does not select a colliding name"
fi

plain_key=$(printf '%s' git.example.invalid/team/work | git -C "$PROJECT_DIR" hash-object --stdin)
dotgit_key=$(printf '%s' git.example.invalid/team/work.git | git -C "$PROJECT_DIR" hash-object --stdin)
printf 'PLAIN_NAME_SENTINEL\n' >"$DOCS/projects/repo-$plain_key.md"
printf 'DOTGIT_NAME_SENTINEL\n' >"$DOCS/projects/repo-$dotgit_key.md"
publish "$DOCS"
git -C "$identity_b" remote set-url origin https://git.example.invalid/team/work.git.git
git -C "$identity_a" config --local agentMemory.projectId GIT.EXAMPLE.INVALID/team/work.git
named_dotgit_output=$(printf '%s' "$anonymous_payload" | bash "$HOOK" project)
origin_dotgit_output=$(jq -n --arg cwd "$identity_b" '{cwd:$cwd}' | bash "$HOOK" project)
if [[ "$named_dotgit_output" == *DOTGIT_NAME_SENTINEL* && "$named_dotgit_output" != *PLAIN_NAME_SENTINEL* \
   && "$origin_dotgit_output" == *DOTGIT_NAME_SENTINEL* ]]; then
  ok "an explicit identity preserves a dotgit suffix in the repository name"
else
  ng "an explicit identity preserves a dotgit suffix in the repository name"
fi

publish "$DOCS" MEMORY.md
output="$(printf '%s' "$payload" | bash "$HOOK")"
if printf '%s' "$output" | grep -q '<personal-memory-warning>' \
  && ! printf '%s' "$output" | grep -qF "$secret_value" \
  && ! printf '%s' "$output" | grep -q CORE_SENTINEL; then
  ok "secret candidate withholds its value and the whole memory payload"
else
  ng "secret candidate withholds its value and the whole memory payload"
fi

lookup_status=0
output=$(printf '%s' '{"prompt":"index"}' | bash "$HOOK" lookup 2>/dev/null) || lookup_status=$?
if [ "$lookup_status" -eq 2 ] && ! printf '%s' "$output" | grep -qF "$secret_value"; then
  ok "lookup does not emit an index with secret candidates"
else
  ng "lookup does not emit an index with secret candidates"
fi
search_status=0
output=$(bash "$HOOK" search '個人記憶' 2>/dev/null) || search_status=$?
if [ "$search_status" -eq 2 ] && [ -z "$output" ]; then
  ok "search withholds candidates derived from an unsafe index"
else
  ng "search withholds candidates derived from an unsafe index"
fi
printf '# Index\nINDEX_SENTINEL\n' >"$DOCS/MEMORY.md"
printf '# 余分な記述を見分ける\n条件ではおなじやりかたでよい。\n' >"$DOCS/conditional-threshold.md"
publish "$DOCS"
quoted=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,prompt:"「おなじやりかたでよい」はどれ？"}')
output=$(printf '%s' "$quoted" | bash "$HOOK" lookup)
if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext | contains("語句検索の候補: conditional-threshold.md")' >/dev/null; then
  ok "automatic lookup finds a quoted sentence fragment outside memory headings"
else
  ng "automatic lookup finds a quoted sentence fragment outside memory headings"
fi
printf '# SpectralDB\n検索取得_SENTINEL\n承認後に再開する。\n' >"$DOCS/spectraldb.md"
printf '# Capture hardware\n映像の問題に対応する。\n無関係_SENTINEL\n' >"$DOCS/capture.md"
publish "$DOCS"
output=$(printf '%s' '{"prompt":"承認した。再開せよ"}' | bash "$HOOK" lookup)
if printf '%s' "$output" | jq -er '.hookSpecificOutput.additionalContext | select(contains("INDEX_SENTINEL") and startswith("[記憶検索]") and (contains("[作業継続]") | not))' | grep -q '0件一致、本文取得0件'; then
  ok "zero matches still inject the index without task policy"
else
  ng "zero matches still inject the index without task policy"
fi
output=$(bash "$HOOK" lookup '論点をそらさず、問題を増やさないルールを作る。コンテキストがすぐ圧縮されるので、対応を考える。')
if printf '%s' "$output" | jq -er '.hookSpecificOutput.additionalContext | contains("0件一致、本文取得0件") and (contains("無関係_SENTINEL") | not)' >/dev/null; then
  ok "generic problem and response words do not retrieve unrelated memory"
else
  ng "generic problem and response words do not retrieve unrelated memory"
fi
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"lookup-test",prompt:"SpectralDB の問題に対応するため設定を調べる",hook_event_name:"UserPromptSubmit"}')
# Windows Python の既定文字コードでも UTF-8 の hook JSON を読めることを含める。
automatic_output=$(printf '%s' "$lookup_payload" | jq '.session_id += "-automatic"' | PYTHONIOENCODING=cp932 bash "$HOOK" lookup)
if printf '%s' "$automatic_output" | jq -e '.hookSpecificOutput.additionalContext | contains("spectraldb.md") and (contains("検索取得_SENTINEL") | not) and (contains("本文未取得") | not)' >/dev/null; then
  ok "automatic lookup offers candidates without injecting unselected bodies"
else
  ng "automatic lookup offers candidates without injecting unselected bodies"
fi
checked_lookup() {
  printf '%s' "$1" | python3 -c '
import json, re, shlex, sys
from pathlib import Path

text = json.load(sys.stdin.buffer)["hookSpecificOutput"]["additionalContext"]
if re.search(r"git (?:-C .* )?show\b", text):
    sys.exit(1)
for line in text.splitlines():
    if "inject-memory.sh" in line and "bash " in line:
        args = shlex.split(line.split("bash ", 1)[1])
        if len(args) >= 3 and args[1] == "lookup" and Path(args[0]).samefile(sys.argv[1]):
            sys.exit(0)
sys.exit(1)
' "$HOOK"
}
if checked_lookup "$automatic_output"; then
  ok "automatic lookup advertises only checked body retrieval"
else
  ng "automatic lookup advertises only checked body retrieval"
fi
# Explicit retrieval still exercises delivery tracking, ranking, sections and scanning.
lookup() { printf '%s' "$lookup_payload" | jq '.memory_lookup_manual = true' | PYTHONIOENCODING=cp932 bash "$HOOK" lookup; }
output=$(lookup)
if printf '%s' "$output" | jq -er '.hookSpecificOutput | select(.hookEventName=="UserPromptSubmit") | .additionalContext | select(contains("無関係_SENTINEL") | not)' | grep -q 検索取得_SENTINEL; then
  ok "an explicit query retrieves committed memory without unrelated body matches"
else
  ng "an explicit query retrieves committed memory without unrelated body matches"
fi
output=$(lookup)
if printf '%s' "$output" | jq -er '.hookSpecificOutput.additionalContext | select(contains("INDEX_SENTINEL") | not)' | grep -q '既読' && ! printf '%s' "$output" | grep -q 検索取得_SENTINEL; then
  ok "manual lookup omits the index and already delivered bodies"
else
  ng "manual lookup omits the index and already delivered bodies"
fi

# Index-only vocabulary routes to the right document; incidental prose stays a candidate.
printf '\n- [記憶システム](context.md) — 索引と本文の読み込み\n' >>"$DOCS/MEMORY.md"
printf '# Context support\nINDEX_ROUTE_BODY\n' >"$DOCS/context.md"
printf '# Local cache\nSQLite の個人記憶を複数の端末で同期します。\n' >"$DOCS/shared-cache.md"
printf '# SQLite\n認証と失効\n' >"$DOCS/db.md"
printf '# Other project プロジェクト記憶\n## 削除\n記憶を整理し索引を確認した。\nINCIDENTAL_MEMORY_BODY\n' >"$DOCS/other-project.md"
publish "$DOCS"

for phrase in 'きおくしすてむどうなってる' '記憶ｼｽﾃﾑ' '記憶しすてむ'; do
  output=$(jq -n --arg p "$phrase" '{prompt:$p}' | bash "$HOOK" lookup)
  if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext | contains("語句検索の候補: context.md") and (contains("INDEX_ROUTE_BODY") | not)' >/dev/null; then
    ok "automatic lookup uses the indexed title for $phrase"
  else
    ng "automatic lookup uses the indexed title for $phrase"
  fi
done
output=$(bash "$HOOK" search '記憶システム' | tr -d '\r')
if [[ "$output" == *$'\ncontext.md\n'*other-project.md* && "$output" != *BODY* && "$output" != *INDEX_SENTINEL* ]]; then
  ok "a reformulated search lists all matches in order without retrieving unrelated bodies"
else
  ng "a reformulated search lists all matches in order without retrieving unrelated bodies"
fi
output=$(bash "$HOOK" search '個人記憶 SQLite 同期' | tr -d '\r')
if [[ "$output" == *$'\nshared-cache.md\n'*db.md* ]]; then
  ok "a multi-term follow-up favors the combined topic over a title sharing only one term"
else
  ng "a multi-term follow-up favors the combined topic over a title sharing only one term"
fi
output=$(bash "$HOOK" search 'ZXWAQNonexistent')
if [[ "$output" == *0件* ]]; then
  ok "a successful empty search is distinct from a missing database"
else
  ng "a successful empty search is distinct from a missing database"
fi
output=$(bash "$HOOK" lookup '記憶システム')
if [[ "$output" == *INDEX_ROUTE_BODY* && "$output" != *INCIDENTAL_MEMORY_BODY* && "$output" != *INDEX_SENTINEL* ]]; then
  ok "a focused follow-up retrieves the exact indexed topic without weaker matches or a repeated index"
else
  ng "a focused follow-up retrieves the exact indexed topic without weaker matches or a repeated index"
fi
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"index-routing",prompt:"記憶を整理して不要なものを削除し、索引をつける"}')
output=$(printf '%s' "$lookup_payload" | bash "$HOOK" lookup)
if printf '%s' "$output" | jq -er '.hookSpecificOutput.additionalContext | (split("\n") | map(select(startswith("語句検索の候補"))) | join("\n") | contains("context.md") and contains("other-project.md")) and (contains("INDEX_ROUTE_BODY") | not) and (contains("INCIDENTAL_MEMORY_BODY") | not)' >/dev/null; then
  ok "index cues expose candidates without committing to incidental body matches"
else
  ng "index cues expose candidates without committing to incidental body matches"
fi
output=$(bash "$HOOK" lookup '記憶を整理して索引をつける')
if printf '%s' "$output" | grep -q INCIDENTAL_MEMORY_BODY; then
  ok "explicit lookup can still retrieve body-only candidates"
else
  ng "explicit lookup can still retrieve body-only candidates"
fi
output=$(bash "$HOOK" lookup MEMORY.md)
if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext | contains("INDEX_SENTINEL") and contains("<retrieved-memory path=\"MEMORY.md\">") and contains("索引の版: ")' >/dev/null; then
  ok "an explicitly selected index is retrieved rather than silently excluded"
else
  ng "an explicitly selected index is retrieved rather than silently excluded"
fi
printf '# Memory conventions\nCONVENTIONS_BODY\n' >"$DOCS/CONVENTIONS.md"
publish "$DOCS"
output=$(bash "$HOOK" lookup CONVENTIONS.md)
if printf '%s' "$output" | grep -q CONVENTIONS_BODY; then
  ok "an explicitly selected protocol is retrieved in full"
else
  ng "an explicitly selected protocol is retrieved in full"
fi
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"lookup-test",prompt:"SpectralDB の問題に対応するため設定を調べる",hook_event_name:"UserPromptSubmit"}')
printf '# SpectralDB\n新規記憶_SENTINEL\n' >"$DOCS/new-topic.md"
publish "$DOCS"
output=$(lookup)
if printf '%s' "$output" | grep -q 新規記憶_SENTINEL; then
  ok "newly committed memory is found without changing hook rules"
else
  ng "newly committed memory is found without changing hook rules"
fi
printf '%s' "$lookup_payload" | bash "$HOOK" >/dev/null
output=$(lookup)
if printf '%s' "$output" | grep -q 検索取得_SENTINEL; then
  ok "a new context resets retrieved-memory tracking"
else
  ng "a new context resets retrieved-memory tracking"
fi
output=$(lookup)
printf '%s' "$lookup_payload" | bash "$HOOK" project >/dev/null
output=$(lookup)
if printf '%s' "$output" | grep -q 検索取得_SENTINEL; then
  ok "Claude's project startup hook resets retrieved-memory tracking"
else
  ng "Claude's project startup hook resets retrieved-memory tracking"
fi
publish "$DOCS" new-topic.md
lookup_status=0
output=$(lookup 2>/dev/null) || lookup_status=$?
if [ "$lookup_status" -eq 2 ] && ! printf '%s' "$output" | grep -qF "$secret_value"; then
  ok "lookup fails before task execution without emitting secret candidates"
else
  ng "lookup fails before task execution without emitting secret candidates"
fi
for config in claude/settings.json codex/hooks.json; do
  if jq -e '[.hooks.UserPromptSubmit[].hooks[] | select(.command | contains("inject-memory.sh") and endswith(" lookup"))] | length == 1' "$HOOK_DIR/../../$config" >/dev/null; then
    ok "$config performs lookup on every user input"
  else
    ng "$config performs lookup on every user input"
  fi
done

# Meaningful approval queries retain the word that acknowledgement-only prompts omit.
output=$(bash "$HOOK" lookup '承認の手順')
if printf '%s' "$output" | grep -q 検索取得_SENTINEL; then
  ok "approval remains searchable in a substantive request"
else
  ng "approval remains searchable in a substantive request"
fi

# Fixed relevance set: a second lookup must not promote an incidental fourth hit.
for name in a b c; do
  printf '# LookupTarget\nPRIMARY_%s\n' "$name" >"$DOCS/$name.md"
done
printf '# Other topic\nLookupTarget INCIDENTAL_FOURTH\n' >"$DOCS/z.md"
publish "$DOCS"
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"ranking",prompt:"LookupTarget"}')
output=$(printf '%s' "$lookup_payload" | bash "$HOOK" lookup)
if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext
  | contains("INDEX_SENTINEL") and (contains("PRIMARY_a") | not) and (contains("z.md") | not)
  and (split("\n") | any(. == "語句検索の候補: a.md, b.md"))' >/dev/null; then
  ok "automatic lookup lists the two strongest candidates for a broad match"
else
  ng "automatic lookup lists the two strongest candidates for a broad match"
fi
output=$(lookup)
if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext
  | contains("PRIMARY_a") and contains("PRIMARY_b") and contains("PRIMARY_c")
  and (contains("INCIDENTAL_FOURTH") | not)' >/dev/null; then
  ok "manual lookup still retrieves three matching bodies"
else
  ng "manual lookup still retrieves three matching bodies"
fi
output=$(lookup)
if ! printf '%s' "$output" | grep -q INCIDENTAL_FOURTH && printf '%s' "$output" | grep -q '既読'; then
  ok "already read candidates do not refill slots with weaker matches"
else
  ng "already read candidates do not refill slots with weaker matches"
fi

printf '# Vault_Backup\nVAULT_BODY\n' >"$DOCS/archives-1.md"
printf '# 印刷プレビュー\nPRINT_BODY\n' >"$DOCS/guide.md"
printf '\n- [サーバー](another.md) — 記憶システムとの比較\n' >>"$DOCS/MEMORY.md"
printf '# どうなってる\nGENERIC_ENDING\n' >"$DOCS/aaa.md"
printf '# 音\nSHORT_QUERY\n' >"$DOCS/sound.md"
printf '# 比較資料\nSECONDARY_TOPIC\n' >"$DOCS/another.md"
printf '# 記憶の整理\nシステムと記憶\nDISTRACTOR\n' >"$DOCS/projects/github.com-shishi-dotfiles.md"
publish "$DOCS"
output=$(bash "$HOOK" lookup '記憶システム')
if [[ "$output" == *INDEX_ROUTE_BODY* && "$output" == *another.md* && "$output" != *SECONDARY_TOPIC* ]]; then
  ok "an exact index title takes precedence over an incidental mention in an index description"
else
  ng "an exact index title takes precedence over an incidental mention in an index description"
fi
output=$(bash "$HOOK" lookup 音)
if [[ "$output" == *SHORT_QUERY* ]]; then ok "an explicit short query is searchable"; else ng "an explicit short query is searchable"; fi
output=$(printf '%s' '{"prompt":"きおくしすてむどうなってる"}' | bash "$HOOK" lookup)
if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext | contains("語句検索の候補: context.md")' >/dev/null; then
  ok "a shared kana term in the title ranks above a hiragana sentence ending"
else
  ng "a shared kana term in the title ranks above a hiragana sentence ending"
fi
for phrase in 'ＶＡＵＬＴ－ＢＡＣＫＵＰ' 'vaultBackup' 'vault backup'; do
  output=$(bash "$HOOK" lookup "$phrase")
  if [[ "$output" == *VAULT_BODY* ]]; then ok "$phrase finds an identifier"; else ng "$phrase finds an identifier"; fi
done
for phrase in 'いんさつぷれびゅーをみたい' '印刷ﾌﾟﾚﾋﾞｭｰ'; do
  output=$(bash "$HOOK" lookup "$phrase")
  if [[ "$output" == *PRINT_BODY* ]]; then ok "$phrase finds the topic"; else ng "$phrase finds the topic"; fi
done
output=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,prompt:"「記憶システム」を確認"}' | bash "$HOOK" lookup)
if printf '%s' "$output" | jq -e '.hookSpecificOutput.additionalContext | contains("語句検索の候補: context.md")' >/dev/null; then
  ok "a quoted index title outranks scattered words in the current project"
else
  ng "a quoted index title outranks scattered words in the current project"
fi

printf '# LookupTarget\nCURRENT_PROJECT\n' >"$DOCS/projects/github.com-shishi-dotfiles.md"
publish "$DOCS"
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"project-ranking",prompt:"LookupTarget"}')
output=$(lookup)
if printf '%s' "$output" | grep -q CURRENT_PROJECT; then
  ok "current project ranks ahead of equivalent general matches"
else
  ng "current project ranks ahead of equivalent general matches"
fi

cat >"$DOCS/sections.md" <<'EOF'
---
retrieval: sections
description: QuartzDB and AmberDB storage reference
---
# Storage reference
GLOBAL_CONDITION: only on the test platform.
## QuartzDB
QUARTZ_BODY
### Restore
RESTORE_CONDITION
## AmberDB
AMBER_BODY
EOF
publish "$DOCS"
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"sections",prompt:"QuartzDB"}')
output=$(lookup)
if printf '%s' "$output" | grep -q QUARTZ_BODY && printf '%s' "$output" | grep -q GLOBAL_CONDITION \
  && printf '%s' "$output" | grep -q RESTORE_CONDITION && ! printf '%s' "$output" | grep -q AMBER_BODY; then
  ok "section lookup retains the preamble and complete nested conditions"
else
  ng "section lookup retains the preamble and complete nested conditions"
fi
sed 's/AMBER_BODY/AMBER_CHANGED/' "$DOCS/sections.md" >"$TMP/sections"
cp "$TMP/sections" "$DOCS/sections.md"
publish "$DOCS"
output=$(lookup)
if ! printf '%s' "$output" | grep -q QUARTZ_BODY; then
  ok "unrelated section updates do not repeat the read section"
else
  ng "unrelated section updates do not repeat the read section"
fi
lookup_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"sections",prompt:"AmberDB"}')
output=$(lookup)
if printf '%s' "$output" | grep -q AMBER_CHANGED && printf '%s' "$output" | grep -q GLOBAL_CONDITION; then
  ok "another section is still unread and includes shared conditions"
else
  ng "another section is still unread and includes shared conditions"
fi
output=$(bash "$HOOK" lookup sections.md)
if printf '%s' "$output" | grep -q QUARTZ_BODY && printf '%s' "$output" | grep -q AMBER_CHANGED \
  && ! printf '%s' "$output" | grep -q '<personal-memory-index>'; then
  ok "an exact path retrieves the complete source without repeating the index"
else
  ng "an exact path retrieves the complete source without repeating the index"
fi
output=$(bash "$HOOK" lookup context.md z.md)
if printf '%s' "$output" | grep -q INDEX_ROUTE_BODY && printf '%s' "$output" | grep -q INCIDENTAL_FOURTH \
  && ! printf '%s' "$output" | grep -q '<personal-memory-index>'; then
  ok "several exact paths are retrieved in one lookup"
else
  ng "several exact paths are retrieved in one lookup"
fi
publish "$DOCS" sections.md
lookup_status=0
output=$(bash "$HOOK" lookup QuartzDB 2>/dev/null) || lookup_status=$?
if [ "$lookup_status" -eq 2 ] && ! printf '%s' "$output" | grep -q QUARTZ_BODY; then
  ok "secret scan covers the whole source even outside selected sections"
else
  ng "secret scan covers the whole source even outside selected sections"
fi

# Claude は hook 出力 1 つあたり 10,000 文字を超えると先頭だけのプレビューに置き換えるため、
# 起動時の CORE とプロジェクト記憶を別の hook 出力に分け、それぞれを全文で渡す。
chars() { printf '%s' "$1" | python3 -c 'import sys; print(len(sys.stdin.buffer.read().decode("utf-8").encode("utf-16-le")) // 2)' | tr -d '\r'; }
contains() { case "$1" in *"$2"*) return 0 ;; *) return 1 ;; esac; }
large_body() { # $1=title $2=line prefix $3=tail sentinel
  printf '# %s\n' "$1"
  for i in $(seq 1 170); do
    printf -- '- %sの規則その%s。応答・設計・検証の手順を長めに書いた行です。\n' "$2" "$i"
  done
  printf '%s\n' "$3"
}
LARGE_DIR="$TMP/large-memory"
mkdir -p "$LARGE_DIR/projects"
large_body Index 索引 INDEX_TAIL_SENTINEL >"$LARGE_DIR/MEMORY.md"
large_body Core 全体方針 CORE_TAIL_SENTINEL >"$LARGE_DIR/CORE.md"
large_body Project プロジェクト PROJECT_TAIL_SENTINEL >"$LARGE_DIR/projects/github.com-shishi-dotfiles.md"
publish "$LARGE_DIR"
core_body=$(cat "$LARGE_DIR/CORE.md")
project_body=$(cat "$LARGE_DIR/projects/github.com-shishi-dotfiles.md")
core_output=$(printf '%s' "$payload" | bash "$HOOK" core)
project_output=$(printf '%s' "$payload" | bash "$HOOK" project)
if [ "$(chars "$core_output")" -lt 10000 ] && contains "$core_output" "$core_body" \
  && ! contains "$core_output" PROJECT_TAIL_SENTINEL && ! contains "$core_output" INDEX_TAIL_SENTINEL; then
  ok "Claude core startup output carries the whole CORE within the hook limit"
else
  ng "Claude core startup output carries the whole CORE within the hook limit ($(chars "$core_output") chars)"
fi
if [ "$(chars "$project_output")" -lt 10000 ] && contains "$project_output" "$project_body" \
  && ! contains "$project_output" CORE_TAIL_SENTINEL && ! contains "$project_output" INDEX_TAIL_SENTINEL; then
  ok "Claude project startup output carries the whole project memory within the hook limit"
else
  ng "Claude project startup output carries the whole project memory within the hook limit ($(chars "$project_output") chars)"
fi

{ cat "$LARGE_DIR/CORE.md"; large_body More 追加方針 CORE_OVERFLOW_SENTINEL; } >"$TMP/core-overflow"
cp "$TMP/core-overflow" "$LARGE_DIR/CORE.md"
publish "$LARGE_DIR"
core_output=$(printf '%s' "$payload" | bash "$HOOK" core)
if [ "$(chars "$core_output")" -lt 10000 ] && ! contains "$core_output" CORE_TAIL_SENTINEL \
  && contains "$core_output" "${revision} CORE.md"; then
  ok "an oversized startup document is replaced by a pinned read instruction"
else
  ng "an oversized startup document is replaced by a pinned read instruction ($(chars "$core_output") chars)"
fi

{ cat "$LARGE_DIR/CORE.md"; large_body More 追加方針 LOOKUP_OVERFLOW_SENTINEL; } >"$LARGE_DIR/long.md"
publish "$LARGE_DIR"
output=$(bash "$HOOK" lookup long.md)
if printf '%s' "$output" | jq -er '.hookSpecificOutput.additionalContext' | grep -qF "${revision} long.md" \
  && ! contains "$output" LOOKUP_OVERFLOW_SENTINEL; then
  ok "an individually oversized lookup offers a read command pinned to the exact document"
else
  ng "an individually oversized lookup offers a read command pinned to the exact document"
fi
output=$(bash "$HOOK" lookup CORE.md projects/github.com-shishi-dotfiles.md)
if checked_lookup "$output"; then
  ok "a batch that exceeds the limit offers individual checked lookup"
else
  ng "a batch that exceeds the limit offers individual checked lookup"
fi
publish "$LARGE_DIR" long.md
lookup_status=0
output=$(bash "$HOOK" lookup long.md 2>/dev/null) || lookup_status=$?
if [ "$lookup_status" -eq 2 ] && [ -z "$output" ]; then
  ok "checked lookup withholds the read command when the oversized source contains a secret candidate"
else
  ng "checked lookup withholds the read command when the oversized source contains a secret candidate"
fi

publish "$DOCS"
# 起動時の既読記録は、その hook が本文を渡した文書だけにする。CORE を出す hook が
# 取り消されても、後の lookup で CORE を取得できなければならない。
manual_lookup() {
  jq -n --arg cwd "$PROJECT_DIR" --arg s "$1" --arg p "$2" '{cwd:$cwd,session_id:$s,prompt:$p,memory_lookup_manual:true}' \
    | bash "$HOOK" lookup
}
jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"split-core"}' \
  | bash "$HOOK" project >/dev/null
if manual_lookup split-core CORE.md | grep -q CORE_SENTINEL; then
  ok "the project startup hook does not record CORE as delivered"
else
  ng "the project startup hook does not record CORE as delivered"
fi
# 2 つの hook は並列に走るので、どちらが先に終わっても両方の記録が残らなければならない。
for order in "project core" "core project"; do
  session="split-both-${order% *}-first"
  for startup in $order; do
    jq -n --arg cwd "$PROJECT_DIR" --arg s "$session" '{cwd:$cwd,session_id:$s}' \
      | bash "$HOOK" "$startup" >/dev/null
  done
  core_lookup=$(manual_lookup "$session" CORE.md)
  project_lookup=$(manual_lookup "$session" projects/github.com-shishi-dotfiles.md)
  if ! printf '%s' "$core_lookup" | grep -q CORE_SENTINEL && printf '%s' "$core_lookup" | grep -q 既読の同一版 \
    && ! printf '%s' "$project_lookup" | grep -q CURRENT_PROJECT && printf '%s' "$project_lookup" | grep -q 既読の同一版; then
    ok "each startup hook records the document it delivered in full ($order)"
  else
    ng "each startup hook records the document it delivered in full ($order)"
  fi
done
# 起動後に CORE が更新されたら、新しい版を一度取得した後は起動時の古い記録で再送しない。
CORE_UPDATE_DIR="$TMP/core-update-memory"
mkdir -p "$CORE_UPDATE_DIR/projects"
printf '# Index\n' >"$CORE_UPDATE_DIR/MEMORY.md"
printf '# Core\nOLD_CORE\n' >"$CORE_UPDATE_DIR/CORE.md"
publish "$CORE_UPDATE_DIR"
startup_core=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"core-update"}' \
  | bash "$HOOK" core)
printf '# Core\nNEW_CORE\n' >"$CORE_UPDATE_DIR/CORE.md"
publish "$CORE_UPDATE_DIR"
first_core=$(manual_lookup core-update CORE.md)
second_core=$(manual_lookup core-update CORE.md)
if contains "$startup_core" OLD_CORE && contains "$first_core" NEW_CORE \
  && contains "$second_core" 既読の同一版 && ! contains "$second_core" NEW_CORE; then
  ok "lookup delivers the updated CORE once after startup"
else
  ng "lookup delivers the updated CORE once after startup"
fi
{ cat "$LARGE_DIR/projects/github.com-shishi-dotfiles.md"; large_body More 追加 PROJECT_OVERFLOW_SENTINEL; } >"$TMP/project-overflow"
cp "$TMP/project-overflow" "$LARGE_DIR/projects/github.com-shishi-dotfiles.md"
publish "$LARGE_DIR"
jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"split-large"}' \
  | bash "$HOOK" project >/dev/null
if manual_lookup split-large projects/github.com-shishi-dotfiles.md | grep -q PROJECT_OVERFLOW_SENTINEL; then
  ok "an omitted project memory is not recorded as delivered"
else
  ng "an omitted project memory is not recorded as delivered"
fi

publish "$DOCS"
settings="$HOOK_DIR/../../claude/settings.json"
if jq -e '[.hooks.SessionStart[].hooks[] | .command | select(contains("inject-memory.sh")) | split(" ")[-1]] | sort == ["core", "project"]' "$settings" >/dev/null; then
  ok "claude/settings.json injects CORE and project memory from separate startup hooks"
else
  ng "claude/settings.json injects CORE and project memory from separate startup hooks"
fi

# 起動時に渡した索引を、その会話の入力で繰り返し渡さない。
index_prompt() { jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"index-once",prompt:"次の作業を進める",hook_event_name:"UserPromptSubmit"}' | bash "$HOOK" lookup; }
index_start() { jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"index-once"}' | bash "$HOOK" "$@"; }
startup=$(index_start)
first=$(index_prompt)
second=$(index_prompt)
if printf '%s' "$startup" | grep -q '</personal-memory-index>' \
  && ! printf '%s' "$first$second" | grep -q '</personal-memory-index>' \
  && printf '%s' "$second" | jq -e '.hookSpecificOutput.additionalContext | contains("版が違うか見当たらなければ") and contains("索引は MEMORY.md") and (split(" lookup") | length == 2)' >/dev/null \
  && [ "$(printf '%s' "$startup" | grep -o '索引の版: [0-9a-f]*' | head -1 | cut -d' ' -f2)" = "$(printf '%s' "$second" | grep -o '(版 [0-9a-f]*)' | head -1 | tr -d '()' | cut -d' ' -f2)" ]; then
  ok "the index is delivered once per context and later prompts point back to it"
else
  ng "the index is delivered once per context and later prompts point back to it"
fi
if index_start | grep -q '</personal-memory-index>'; then
  ok "a new context receives the index again"
else
  ng "a new context receives the index again"
fi
# Claude は project 側で記憶と索引を渡す。索引が入らないときは入力時に渡す。
if index_start project | grep -q '</personal-memory-index>' && ! index_prompt | grep -q '</personal-memory-index>'; then
  ok "a new Claude context receives the index at startup"
else
  ng "a new Claude context receives the index at startup"
fi
# 子エージェントは親と同じ session_id で来ても、会話が別なので索引を受け取る。
if jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"index-once",agent_id:"child-1",prompt:"次の作業を進める",hook_event_name:"UserPromptSubmit"}' \
  | bash "$HOOK" lookup | grep -q '</personal-memory-index>'; then
  ok "a child agent sharing the session id receives the index"
else
  ng "a child agent sharing the session id receives the index"
fi
printf '\n- [索引更新](index-update.md) — 索引の更新を確かめる項目\n' >>"$DOCS/MEMORY.md"
printf -- '---\nname: index-update\ndescription: 索引の更新を確かめる項目\ntype: reference\n---\n\n# 索引更新\n' >"$DOCS/index-update.md"
publish "$DOCS"
if index_prompt | grep -q 'index-update.md'; then
  ok "an updated index is delivered again in the same context"
else
  ng "an updated index is delivered again in the same context"
fi

INDEX_LIMIT_DIR="$TMP/index-limit-memory"
mkdir -p "$INDEX_LIMIT_DIR/projects"
{ printf '# Index\nINDEX_FALLBACK\n'; head -c 6000 /dev/zero | tr '\0' x; } >"$INDEX_LIMIT_DIR/MEMORY.md"
{ printf '# Project\nPROJECT_FALLBACK\n'; head -c 6000 /dev/zero | tr '\0' y; } >"$INDEX_LIMIT_DIR/projects/github.com-shishi-dotfiles.md"
head -c 121000 /dev/zero | tr '\0' z >"$INDEX_LIMIT_DIR/CORE.md"
publish "$INDEX_LIMIT_DIR"
large_index_payload=$(jq -n --arg cwd "$PROJECT_DIR" '{cwd:$cwd,session_id:"index-fallback",prompt:"次へ"}')
startup=$(printf '%s' "$large_index_payload" | bash "$HOOK" project)
fallback_lookup() { printf '%s' "$large_index_payload" | bash "$HOOK" lookup; }
if contains "$startup" PROJECT_FALLBACK && ! contains "$startup" INDEX_FALLBACK && fallback_lookup | grep -q INDEX_FALLBACK; then
  ok "Claude keeps project text and delivers an index that does not fit at startup on input"
else
  ng "Claude keeps project text and delivers an index that does not fit at startup on input"
fi
printf '%s' "$large_index_payload" | bash "$HOOK" >/dev/null
if fallback_lookup | grep -q INDEX_FALLBACK; then
  ok "Codex resends the index when its startup context may be truncated"
else
  ng "Codex resends the index when its startup context may be truncated"
fi

echo "PASS=$PASS FAIL=$FAIL"
[ "$FAIL" -eq 0 ]
