# Claude Code・Antigravity から Codex へ作業を渡す

## 権限とモデルを選ぶ

`command -v codex`、gitleaks、OpenAI の利用枠を確認します。Claude の Bash から直接起動するには、`sandbox.excludedCommands` に `codex:*` が必要です。書き込む場合は `readlink ~/.codex` が dotfiles の `codex/` を指し、共通指示と skills が適用されることも確認します。この条件を満たさない環境で委譲できるのは読み取りだけです。

| 担当 | sandbox とネットワーク |
|---|---|
| 所在探索・原因調査・読解 | `-s read-only`。このモードはネットワークの設定値を無視する |
| 定型修正・テスト追加・実装 | `-s workspace-write`。既定は `NET=false` |
| 依存取得・build・調査などで通信が必須 | 追加の送信先が承認範囲に入ることを確認し、`-s workspace-write` と `NET=true` を組み合わせる。読み取りだけの調査でも、この設定には書込権限が伴う |

読み取り専用の担当は `-s read-only` に `--config features.apps=false --config features.plugins=false --config 'mcp_servers={}'` を加えて起動します。`AGENTS.md` と共有 skill を保ち、コネクターと MCP サーバーを無効にします。プラグインが提供する MCP サーバーも対象です。書き込み作業でプラグイン同梱の skill や承認済みの MCP ツールを使う場合は、必要な機能に対応する `--config` を外し、有効にする接続先とツールを作業に必要なものに絞ります。

未コミットの内容が上書きされると事後の差分からは復元できません。書込範囲が重なる場合は事前に承認範囲内で commit するか、担当範囲を変えます。`writable_roots=[]` でも `$TMPDIR` と `/tmp` には書き込めます。他の委譲の作業ディレクトリも同じ一時領域にあります。

Antigravity から作成・編集・調査・確認・受入・検証を渡す場合は、利用者の明示指定や `kata-models.md` など上位の役割設定で解決した値があれば、モデル・推論量ごとにその値を引き継ぎます。未決定の項目にだけ、読み取り専用でも既定の Astra / xhigh を使います。Claude Code からの定型作業は Luna / high、通常の実装・調査は Sol / medium から選びます。複雑なら Sol / high、影響の広い難題は Astra / high から選びます。特定モデルの挙動検証では指定を維持します。

モデルの渡し方は、決まった値の形で分けます。

- 系統名 (`astra`・`sol`・`luna`) なら、`codex-model <系統>` で最新モデルに解決し、その結果を `DELEGATE_MODEL` に入れます。
- 具体的なモデル ID (例: `gpt-6.3-astra`) なら、`codex debug models` の一覧にあることを確かめ、`codex-model` を通さずにそのまま `DELEGATE_MODEL` に入れます。`codex-model` は系統名しか受け付けず、モデル ID を渡すと終了コード 1 で失敗します。

推論量は `DELEGATE_EFFORT` に入れます。どちらの値も `codex exec` の `--model` と `model_reasoning_effort` に明示します。子のモデル設定はこの CLI のモデルを選びません。

## 入力を作る

```sh
WORK=$(mktemp -d "${TMPDIR:-/tmp}/codex-delegate-XXXXXX") && chmod 700 "$WORK" && echo "$WORK"
```

[共通の入力手順](cli-task.md#入力を用意する)に従い、Write ツールで `prompt.md` を書きます。次の役割文の `<coordinator>` を Claude Code または Antigravity に置き換えて含めます。

```text
You are a delegated worker called by <coordinator>. Do not delegate to another CLI. Pass this restriction to any in-process subagents and return findings to the delegating coordinator if a different CLI is needed.
Do not run an independent review with a new agent. The delegating side reviews afterwards.
Do not commit, stash, or create branches. Leave all changes in the working tree.
```

## 起動して結果を取り出す

以下は Antigravity から読み取り調査を渡す前景実行の例で、既定の Astra / xhigh を入れています。Antigravity と Claude Code のどちらから渡す場合も、「権限とモデルを選ぶ」で決めた値に替えて実行します。系統名なら `codex-model` の引数を替えます。具体的なモデル ID なら、`codex-model` を呼ぶ行を `DELEGATE_MODEL=<モデル ID>` に置き換えます。推論量は `DELEGATE_EFFORT` を替えます。`WORK` を準備で得た実パスにします。

書き込み作業では `-s read-only` を `-s workspace-write` に替え、`ROLE` を担当に合わせます。次の例のうち、プラグイン同梱の skill が必要なら `--config features.plugins=false` を外します。承認済みのコネクターや MCP ツールが必要なら、該当する機能を無効にしている `--config` を外します。必要な接続先とツールだけが有効になる設定で起動します。

許可 prefix が sandbox を照合できるよう `-s` の値をコマンドに直接書きます。準備・記録のコマンドは別々に許可を判定します。委譲中を示す環境変数が子へ届くよう、このブロックは一度の Bash 呼出しで実行します。

```sh
WORK=/tmp/xxxxxxxx   # 1 回目が返したパス
case "${WORK##*/}" in (codex-delegate-??????) ;; (*) exit 96 ;; esac  # 1 回目が作った形でなければ触らない
[ -s "$WORK/prompt.md" ] || exit 96   # パスの貼り間違い、または Write がまだ
command -v codex >/dev/null && command -v jq >/dev/null || { echo 'codex と jq が必要' >&2; exit 1; }
bash "$HOME/.agent-shared/bin/scan-agent-secrets.sh" --files-only "$WORK/prompt.md" || exit 98   # 検出あり・検査不能とも委譲しない
# 起動済みの目印を作る前に解決する。失敗後に再実行しても「起動済み」(96) と誤らないため
DELEGATE_MODEL=$("$HOME/.agent-shared/bin/codex-model" astra) || exit 1
mkdir "$WORK/run.claim" || exit 96    # 既に委譲を起動している、または目印を作れない
cp "$HOME/.agent-shared/skills/agent-delegation/schema.json" "$WORK/schema.json" || {
  rmdir "$WORK/run.claim"
  exit 1
}
NET=false               # ネットワークが要るタスクだけ true(workspace-write でのみ読まれる)
DELEGATE_EFFORT=xhigh
ROLE=explore             # explore / chore / implement
STARTED_AT=$(date +%s)
# 保つため別の行で設定する。export が codex exec に届くよう、このブロックは 1 回の Bash 呼び出しで実行する
export AGENT_DELEGATED_SESSION=1
codex exec -s read-only --model "$DELEGATE_MODEL" \
  --config "model_reasoning_effort=$DELEGATE_EFFORT" \
  --config approval_policy=never \
  --config features.apps=false \
  --config features.plugins=false \
  --config 'mcp_servers={}' \
  --config features.memories=false \
  --config memories.generate_memories=false \
  --config memories.use_memories=false \
  --config "sandbox_workspace_write.network_access=$NET" \
  --config 'sandbox_workspace_write.writable_roots=[]' \
  --output-schema "$WORK/schema.json" \
  --json \
  -o "$WORK/out.json" \
  - < "$WORK/prompt.md" > "$WORK/events.jsonl" 2> "$WORK/run.log"
rc=$?
FINISHED_AT=$(date +%s)
# status と blockers が食い違う結果は error として記録する
TASK_STATUS=$(jq -r 'if type == "object" and ((.status == "done" and (.blockers | length) == 0) or ((.status == "partial" or .status == "blocked") and (.blockers | length) > 0 and all(.blockers[]; test("\\S")))) then .status else "error" end' "$WORK/out.json" 2>/dev/null) || TASK_STATUS=unknown
RUN_RECORD=$(bash "$HOME/.agent-shared/bin/agent-run-record.sh" codex "$DELEGATE_MODEL" "$DELEGATE_EFFORT" "$ROLE" "$STARTED_AT" "$rc" "$WORK/events.jsonl" "$TASK_STATUS" "$FINISHED_AT") || { echo "記録保存失敗。結果は $WORK に保全" >&2; exit 95; }
printf 'Run record: %s\n' "$RUN_RECORD" >&2
printf 'Run artifacts: %s\n' "$WORK" >&2
if [ "$rc" -eq 0 ] && [ -s "$WORK/out.json" ] && jq -e 'type == "object" and ((.status == "done" and (.blockers | length) == 0) or ((.status == "partial" or .status == "blocked") and (.blockers | length) > 0 and all(.blockers[]; test("\\S"))))' "$WORK/out.json" >/dev/null; then
  cat "$WORK/out.json"
  exit 0
fi
tail -c 4000 "$WORK/run.log"
tail -c 4000 "$WORK/events.jsonl"
[ "$rc" -ne 0 ] || rc=97   # 終了コードは 0 だが、JSON が無いか、status と blockers が食い違う (done なのに blockers がある・未完了なのに理由が無い)
exit "$rc"
```

Codex のイベントと最終 JSON は別のファイルです。CLI が失敗すれば終了コードとログ・イベントの末尾各 4,000 バイトを返します。イベント内の失敗、hook による拒否、取得できる実モデルと指定モデルを照合します。実モデルを取得できなければ未確認として扱います。

## 長い実行を追う

Core では同じ子端末を待ちます。Core を使わない場合は起動元の timeout と background の仕様を確かめ、必要なら最初から background で起動します。background では `cross-cli-review` の Claude から Codex への節のパイプラインと同じように標準エラーを `run.log` へ、イベントを `tee` で `events.jsonl` へ書き、`jq` で完了項目を 1 行ずつ報告します。codex と tee の終了コードをそれぞれ確かめます。進捗をすべてファイルへ送ると監視 hook が進行を判定できません。停止と再試行は[同じ実行を追跡する手順](cli-task.md#起動から結果を受け取るまで)に従います。

## 送信範囲と拒否を確認する

委譲先も共有の `agent-memory` と読み取り可能なファイルを参照します。ignored ファイルや repo 外のファイルも対象です。送信先に OpenAI が加わります。別 repo での過去の委譲内容を持ち込まないよう、グローバル設定と起動コマンドの 3 設定で Codex native Memories を無効にします。

PreToolUse hook は受託側でも Bash の実行前に働き、拒否理由を返します。`hooks.state` で `enabled` が省略されていても無効と判断できません。検査対象はコマンド文字列であり、heredoc の本文は含みますが `bash script.sh` のファイル内容は含みません。成果は親が差分と受入結果で判断します。

- `invalid peer certificate: UnknownIssuer` は Bash sandbox 内での TLS 接続でも発生します。Core を使わない直接起動では、除外設定が照合できるよう `codex exec` を関数・エイリアス・`sh -c` で包みません。`echo "$TMPDIR"` が `/tmp/claude-*` なら sandbox 内、システムの一時領域なら外です。
- `Operation not permitted` の場合は経路、実効 sandbox 設定、hook のログを調べます。拒否や sandbox を無断で弱めません。既存の許可経路を調べ、Claude Code が司令塔なら同じ CLI の子への割当や司令塔による引取りも検討します。必要な場合だけ根拠と最小権限を示して承認を求めます。
- 認証・利用枠の失敗はログ末尾からモデル単位かサービス全体かを分け、[モデル代替](model-fallback.md)に従います。要件を満たす経路があれば元の CLI の復旧を待たずに完遂します。

実行版の入出力は `codex exec --help` と [OpenAI の非対話実行](https://learn.chatgpt.com/docs/non-interactive-mode)で確認できます。
