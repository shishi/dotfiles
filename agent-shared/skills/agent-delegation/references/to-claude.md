# Codex・Antigravity から Claude Code へ作業を渡す

## 権限とモデルを選ぶ

`claude`、`jq`、`gitleaks` を確認します。書込時は `readlink ~/.claude` が dotfiles の `claude/` を指し、`CLAUDE.md` と skills が現在の規則を持つことも確認します。この条件を満たさない環境で委譲できるのは読み取りだけです。

| 担当 | 渡すツール |
|---|---|
| 資料を読む調査・確認 | `Read,Grep,Glob,Skill` |
| 対象を編集しない実操作・計測 | `Read,Grep,Glob,Bash,Skill` |
| 定型修正・実装 | `Read,Grep,Glob,Edit,Write,Skill` |

Antigravity から通常の作業を渡すときは、利用者の明示指定や `kata-models.md` など上位の役割設定で解決した値があれば、モデル・推論量ごとにその値を `DELEGATE_MODEL` と `DELEGATE_EFFORT` に引き継ぎます。未決定の項目にだけ、読み取り専用でも既定の Opus / medium を使います。実操作や時間計測を伴う受入・検証を Claude に渡す場合は、下記の起動例で Bash の許可を絞ります。Codex が Claude に資料を読むだけの調査・確認を委譲した場合は、シェルを使う検証を司令塔の Codex が実行します。

`--permission-mode dontAsk` で作業ディレクトリ外の資料を読む場合は、必要なディレクトリだけを `--add-dir` で渡します。たとえばプラグインの役割定義や比較対象の worktree が該当します。必要な資料を担当が読める場所に用意しても構いません。通常の skill 本文を開かせるには `--tools` に `Skill` を含めます（skill が不要な委譲では外せます）。skill 配下の `references/` や `disable-model-invocation: true` の skill 本文を `Read` で読ませる場合は、必要な skill やプラグインのディレクトリだけを `--add-dir` で渡すか、必要な資料を担当が読める場所に用意します。

Codex からの通常の委譲は Sonnet / medium、複雑な調査・実装は Opus / medium〜high、影響の広い判断や矛盾の検討は Fable / high から選びます。

Codex の workspace-write sandbox は Claude の認証通信・セッション保存を制限します。保存が `EROFS` で失敗するため、起動に必要な `sandbox_permissions: require_escalated` を理由とともに要求します。受託側の Bash も外側の sandbox の外で動きます。既存の sandbox・hook・deny、下のツール制限を維持し、親が必要な許可を扱います。`--bare` や権限 bypass は使いません。

`--allowedTools` は既存の許可に加算されます。書込時は下の `--disallowedTools` を併用し、通常の Git 書込・push・別 CLI への再委譲を拒否します。コマンド形式の照合だけでは間接実行を隔離できないため、役割指示と成果の照合も用います。Agent と MCP は既定で渡しません。同じ CLI 内の子が必要な場合は親が明示許可し、受託中であることと別 CLI への再委譲禁止を引き継がせます。

## 入力を作る

```sh
WORK=$(mktemp -d "${TMPDIR:-/tmp}/claude-delegate-XXXXXX") && chmod 700 "$WORK" && echo "$WORK"
```

[共通の入力手順](cli-task.md#入力を用意する)に従って `prompt.md` を作り、次の役割文の `<coordinator>` を Codex または Antigravity に置き換えて添えます。

```text
<coordinator> が指定した範囲だけを担当してください。
別の CLI への再委譲は禁止です。同じプロセス内の子にもこの制約を伝えてください。別の CLI が必要なら、確認した結果と再割当が必要な理由を司令塔に返してください。
依頼された作業・レビュー・判定は自分で行ってください。別の担当による追加の独立レビューや review-gate は起動しないでください。
commit・stash・ブランチ作成は禁止です。変更は作業ツリーに残してください。
指定された形式で結果と根拠を返してください。構造化報告には指定の JSON スキーマを使ってください。必要な作業や検証が残っていれば partial または blocked とし、理由を添えてください。
```

## 起動して結果を取り出す

以下は Antigravity から読み取り調査を渡す例で、既定の Opus / medium を入れています。`WORK` を準備で得た実パスにします。Antigravity と Codex のどちらから渡す場合も、`DELEGATE_MODEL` と `DELEGATE_EFFORT` を「権限とモデルを選ぶ」で解決したモデルと推論量に替えて実行します。

```sh
WORK=/tmp/claude-delegate-XXXXXX
DELEGATE_MODEL=opus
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
AGENT_DELEGATED_SESSION=1 claude -p --model "$DELEGATE_MODEL" --effort "$DELEGATE_EFFORT" --permission-mode dontAsk --tools Read,Grep,Glob,Skill --strict-mcp-config --json-schema "$SCHEMA" --output-format json < "$WORK/prompt.md" > "$WORK/result.json" 2> "$WORK/run.log"
rc=$?
FINISHED_AT=$(date +%s)
RUN_RECORD=$(bash "$HOME/.agent-shared/bin/agent-run-record.sh" claude "$DELEGATE_MODEL" "$DELEGATE_EFFORT" "$ROLE" "$STARTED_AT" "$rc" "$WORK/result.json" "" "$FINISHED_AT") || exit 95
printf 'Run record: %s\n' "$RUN_RECORD" >&2
[ "$rc" -eq 0 ] || { tail -c 4000 "$WORK/run.log"; exit "$rc"; }
# status と blockers の組合せは schema では強制できないので、ここで確かめる
jq -e '.is_error == false and .subtype == "success" and (.structured_output | type == "object" and ((.status == "done" and (.blockers | length) == 0) or ((.status == "partial" or .status == "blocked") and (.blockers | length) > 0 and all(.blockers[]; test("\\S")))))' "$WORK/result.json" >/dev/null || exit 97
jq '.structured_output' "$WORK/result.json"
```

Antigravity が対象を編集しない受入・検証で実操作や計測を依頼する場合は、上の起動例を `--tools Read,Grep,Glob,Bash,Skill` に替えます。Claude Code では `--disallowedTools` が `--allowedTools` に優先します。司令塔は起動前に、承認済みの検証コマンドと引数を既存の許可規則に照らして確認します。

- 広い許可規則と重ならない場合は、検証コマンドを引数まで指定して直接許可します。たとえば `--allowedTools 'Bash(python3 verify.py)'` を加えます。
- 広い許可規則と重なる例には、`Bash(git:*)` に含まれる `git diff --check` や `Bash(nix develop:*)` に含まれる `nix develop -c python3 verify.py` があります。司令塔は既存の拒否規則と hook に従い、承認済みの操作と引数を一時スクリプトに固定します。内容を確認し、担当が差し替えられない場所に置きます。たとえばリポジトリ外の `/tmp/.../verify.sh` を用意し、`--allowedTools 'Bash(bash /tmp/.../verify.sh)'` のパスを実パスに替えてその起動を許可します。

どちらの場合も、司令塔は起動前に有効な Bash の許可規則を完全一致の規則も含めて承認範囲と照合します。承認範囲外の変更・外部操作・再委譲を許す規則はすべて `--disallowedTools` で拒否します。たとえば `--disallowedTools 'Bash(git:*)' 'Bash(nix develop:*)' 'Bash(gh:*)' 'Bash(agy:*)' 'Bash(claude:*)' 'Bash(codex:*)'` を加えます。組み込みの読み取りコマンドは使える場合があります。sandbox 内の Bash が自動許可される構成では `--settings '{"sandbox":{"autoAllowBashIfSandboxed":false}}'` も加えます。

書込時は `ROLE` を `chore` か `implement` に替え、上の Claude コマンドだけを変更します。次は `src/` の編集と `python3 verify.py` の実行が承認済みの場合です。`Edit` のパス指定は `Write` にも適用されます。Bash が不要なら使用ツールと事前許可から外します。

```sh
AGENT_DELEGATED_SESSION=1 claude -p --model "$DELEGATE_MODEL" --effort "$DELEGATE_EFFORT" --permission-mode dontAsk --tools Read,Grep,Glob,Edit,Write,Bash,Skill --allowedTools 'Edit(./src/**)' 'Bash(python3 verify.py)' --disallowedTools 'Bash(agy:*)' 'Bash(codex:*)' 'Bash(git commit:*)' 'Bash(git push:*)' 'Bash(git stash:*)' 'Bash(git checkout:*)' 'Bash(git switch:*)' 'Bash(git merge:*)' 'Bash(git rebase:*)' 'Bash(git pull:*)' 'Bash(git cherry-pick:*)' 'Bash(git branch:*)' --strict-mcp-config --json-schema "$SCHEMA" --output-format json < "$WORK/prompt.md" > "$WORK/result.json" 2> "$WORK/run.log"
```

`modelUsage` で実モデルを確認し、指定モデルと照合します。`permission_denials` で必要な操作が拒否された場合は、代替操作の証拠か未完了理由を確かめます。実行期限で停止した場合は、最終 JSON がなくても途中の編集が残ります。[終了コードと成果の照合](cli-task.md#起動から結果を受け取るまで)に従います。

CLI の構造化出力と権限は [Claude Code の非対話実行](https://code.claude.com/docs/en/headless)と[権限規則](https://code.claude.com/docs/en/permissions)で確認できます。
