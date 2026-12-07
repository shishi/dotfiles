# Codex・Antigravity から Claude Code へ作業を渡す

## 権限とモデルを選ぶ

`claude`、`jq`、`gitleaks` を確認します。書込時は `readlink ~/.claude` が dotfiles の `claude/` を指し、`CLAUDE.md` と skills が現在の規則を持つことも確認します。この条件を満たさない環境で委譲できるのは読み取りだけです。

| 担当 | 渡すツールと許可 |
|---|---|
| 探索・調査 | `Read,Grep,Glob`。シェルを使う検証は司令塔が実行する |
| 定型修正・実装 | `Read,Grep,Glob,Edit,Write`、必要な場合だけ Bash。対象パスと検証コマンドを事前許可する |

Antigravity から実作業を渡す場合は Opus / medium を使います。Codex からの通常の委譲は Sonnet / medium、複雑な調査・実装は Opus / medium〜high、影響の広い判断や矛盾の検討は Fable / high から選びます。

Codex の workspace-write sandbox は Claude の認証通信・セッション保存を制限します。保存が `EROFS` で失敗するため、起動に必要な `sandbox_permissions: require_escalated` を理由とともに要求します。受託側の Bash も外側の sandbox の外で動きます。既存の sandbox・hook・deny、下のツール制限を維持し、親が必要な許可を扱います。`--bare` や権限 bypass は使いません。

`--allowedTools` は既存の許可に加算されます。書込時は下の `--disallowedTools` を併用し、通常の Git 書込・push・別 CLI への再委譲を拒否します。コマンド形式の照合だけでは間接実行を隔離できないため、役割指示と成果の照合も用います。Agent と MCP は既定で渡しません。同じ CLI 内の子が必要な場合は親が明示許可し、受託中であることと別 CLI への再委譲禁止を引き継がせます。

## 入力を作る

```sh
WORK=$(mktemp -d "${TMPDIR:-/tmp}/claude-delegate-XXXXXX") && chmod 700 "$WORK" && echo "$WORK"
```

[共通の入力手順](cli-task.md#入力を用意する)に従って `prompt.md` を作り、次の役割文の `<coordinator>` を Codex または Antigravity に置き換えて添えます。

```text
You are a delegated worker called by <coordinator>. Work only on the supplied scope.
Do not delegate to another CLI. Pass this restriction to any in-process subagents. Return evidence and any required reassignment to the delegating coordinator.
Do not run an independent review, commit, stash, or create branches. The coordinator verifies and reviews your work. Leave changes in the working tree.
Return the supplied JSON schema. Report partial or blocked when required work or verification is incomplete; do not claim done merely because a tool ran.
```

## 起動して結果を取り出す

以下は探索例です。`WORK` を準備で得た実パスにし、選んだモデルと推論量を指定します。Antigravity からの実作業では `DELEGATE_MODEL=opus` と `DELEGATE_EFFORT=medium` を使います。

```sh
WORK=/tmp/claude-delegate-XXXXXX
DELEGATE_MODEL=sonnet
DELEGATE_EFFORT=medium
ROLE=explore
command -v claude >/dev/null && command -v jq >/dev/null || { echo 'claude と jq が必要' >&2; exit 1; }
bash "$HOME/.agent-shared/bin/scan-agent-secrets.sh" --files-only "$WORK/prompt.md" || exit 98   # 検出あり・検査不能とも委譲しない
mkdir "$WORK/run.claim" || exit 96
SCHEMA=$(jq -c . "$HOME/.agent-shared/skills/agent-delegation/schema.json") || {
  rmdir "$WORK/run.claim"
  exit 1
}
STARTED_AT=$(date +%s)
AGENT_DELEGATED_SESSION=1 claude -p --model "$DELEGATE_MODEL" --effort "$DELEGATE_EFFORT" --permission-mode dontAsk --tools Read,Grep,Glob --strict-mcp-config --json-schema "$SCHEMA" --output-format json < "$WORK/prompt.md" > "$WORK/result.json" 2> "$WORK/run.log"
rc=$?
FINISHED_AT=$(date +%s)
RUN_RECORD=$(bash "$HOME/.agent-shared/bin/agent-run-record.sh" claude "$DELEGATE_MODEL" "$DELEGATE_EFFORT" "$ROLE" "$STARTED_AT" "$rc" "$WORK/result.json" "" "$FINISHED_AT") || exit 95
printf 'Run record: %s\n' "$RUN_RECORD" >&2
[ "$rc" -eq 0 ] || { tail -c 4000 "$WORK/run.log"; exit "$rc"; }
# status と blockers の組合せは schema では強制できないので、ここで確かめる
jq -e '.is_error == false and .subtype == "success" and (.structured_output | type == "object" and ((.status == "done" and (.blockers | length) == 0) or ((.status == "partial" or .status == "blocked") and (.blockers | length) > 0 and all(.blockers[]; test("\\S")))))' "$WORK/result.json" >/dev/null || exit 97
jq '.structured_output' "$WORK/result.json"
```

書込時は `ROLE` を `chore` か `implement` に替え、上の Claude コマンドだけを変更します。次は `src/` の編集と `python3 verify.py` の実行が承認済みの場合です。`Edit` のパス指定は `Write` にも適用されます。Bash が不要なら使用ツールと事前許可から外します。

```sh
AGENT_DELEGATED_SESSION=1 claude -p --model "$DELEGATE_MODEL" --effort "$DELEGATE_EFFORT" --permission-mode dontAsk --tools Read,Grep,Glob,Edit,Write,Bash --allowedTools 'Edit(./src/**)' 'Bash(python3 verify.py)' --disallowedTools 'Bash(agy:*)' 'Bash(codex:*)' 'Bash(git commit:*)' 'Bash(git push:*)' 'Bash(git stash:*)' 'Bash(git checkout:*)' 'Bash(git switch:*)' 'Bash(git merge:*)' 'Bash(git rebase:*)' 'Bash(git pull:*)' 'Bash(git cherry-pick:*)' 'Bash(git branch:*)' --strict-mcp-config --json-schema "$SCHEMA" --output-format json < "$WORK/prompt.md" > "$WORK/result.json" 2> "$WORK/run.log"
```

`modelUsage` で実モデルを確認し、指定モデルと照合します。`permission_denials` で必要な操作が拒否された場合は、代替操作の証拠か未完了理由を確かめます。実行期限で停止した場合は、最終 JSON がなくても途中の編集が残ります。[終了コードと成果の照合](cli-task.md#起動から結果を受け取るまで)に従います。

CLI の構造化出力と権限は [Claude Code の非対話実行](https://code.claude.com/docs/en/headless)と[権限規則](https://code.claude.com/docs/en/permissions)で確認できます。
