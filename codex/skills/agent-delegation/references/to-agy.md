# Antigravity に一般作業を渡す

利用者が委譲先に Antigravity を指定した場合に、最上位の司令塔が読み取り調査などを依頼します。利用枠が少ないため、自動委譲・独立レビュー・レビューの代替先からは除外します。

## 入力を用意する

対象 repo で [認証方式と送信先](execution.md#antigravity-を起動する場合)を確認し、`mktemp -d` で自分だけが読める作業用ディレクトリを repo 外に作ります。[共通の入力手順](cli-task.md#入力を用意する)に従い、その中の `prompt.md` に問い・担当範囲・必要な証拠・委譲元を記します。読み取り調査では編集を禁じ、別 CLI への再委譲・独立レビュー・commit を禁止します。子にも同じ制約を引き継ぎ、別 CLI が必要なら司令塔に返すよう指定します。

## 起動して結果を取り出す

次は読み取り調査の例です。`WORK` に準備したディレクトリを指定します。通常の承認と拒否規則を使い、ターミナルの sandbox が利用できる環境で起動します。Herdr Core では子端末で実行します。

```sh
WORK=/tmp/agy-delegate-XXXXXX
command -v agy >/dev/null && command -v jq >/dev/null || exit 1
SCHEMA="$HOME/.agent-shared/skills/agent-delegation/schema.json"
[ -r "$SCHEMA" ] && [ -s "$WORK/prompt.md" ] || exit 96
bash "$HOME/.agent-shared/bin/scan-agent-secrets.sh" --files-only "$WORK/prompt.md" || exit 98
mkdir "$WORK/run.claim" || exit 96
STARTED_AT=$(date +%s)
jq -Rsc '{event:"user", message:{content:.}}' "$WORK/prompt.md" > "$WORK/input.jsonl" || exit 96
AGENT_DELEGATED_SESSION=1 agy --input-format stream-json --output-format stream-json --mode plan --sandbox --disable-slash-commands --json-schema "$SCHEMA" < "$WORK/input.jsonl" > "$WORK/events.jsonl" 2> "$WORK/run.log"
rc=$?
jq -nce '[inputs | select(.event == "result") | .result] | select(length == 1) | .[0]' "$WORK/events.jsonl" > "$WORK/result.json" || { [ "$rc" -ne 0 ] || rc=97; }
RUN_RECORD=$(bash "$HOME/.agent-shared/bin/agent-run-record.sh" agy default default explore "$STARTED_AT" "$rc" "$WORK/result.json") || exit 95
printf 'Run record: %s\n' "$RUN_RECORD" >&2
[ "$rc" -eq 0 ] || exit "$rc"
jq -e 'select(.status == "SUCCESS") | .structured_output | select((.blockers | type == "array") and ((.status == "done" and (.blockers | length) == 0) or ((.status | IN("partial","blocked")) and (.blockers | length) > 0 and all(.blockers[]; test("\\S")))))' "$WORK/result.json" || exit 97
```

標準入力には依頼文全体を一つの `user` イベントとして渡します。標準出力は 1 行に 1 イベントの JSON で、最後の `result` イベントの `result.structured_output` に指定した形式の回答が入ります。`findings` を対象ファイルと照合し、未完了なら理由を確認します。実行記録には採否と検証結果を追記します。[共通の照合手順](cli-task.md#成果を照合する)・[Antigravity の非対話実行](https://antigravity.google/docs/cli/headless/)
