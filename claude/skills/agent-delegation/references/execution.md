# 別 CLI の認証・送信先と実行記録

## 起動前に認証と送信先を確認する

下の手順で委譲先の認証方式と実際の接続先を確かめます。承認要求には AGENTS.md の事前承認、対象 repo・担当範囲・入力ファイル、送信先と秘密情報検査の結果を示します。CLI が追加で読む指示・関連記憶・ファイル・コマンド出力の範囲も含めます。対象範囲や接続先が変われば、承認範囲と照合し直します。認証について報告するのは方式と接続先ホストだけです。ログイン状態の生出力、認証情報、アカウントや環境変数の一覧を出力しません。

### Claude Code を起動する場合

`claude auth status --json` の `loggedIn`、`authMethod`、`apiProvider` を確認します。実行環境と読み込む settings の `env` の両方で、`ANTHROPIC_BASE_URL`・`CLAUDE_CODE_USE_BEDROCK`・`CLAUDE_CODE_USE_VERTEX`・`CLAUDE_CODE_USE_FOUNDRY` の上書きを調べます。

### Codex を起動する場合

1. `codex login status` の結果から認証方式だけを抽出します。
2. 確認用 app-server に、本番の起動行と同じ `-c`・`--config` を渡します。app-server は `--profile` を受け付けません。profile を使う場合は `$CODEX_HOME/<名前>.config.toml` の `model_provider`、`model_providers`、`openai_base_url` を葉のキーごとに `-c` で渡します。例えば `model_providers.<id>.base_url` です。起動行が上書きするキーは重ねません。`CODEX_HOME` の既定は `~/.codex` です。
3. app-server の `config/read` で `model_provider`、選択した provider の `base_url`、組み込み provider に対する `openai_base_url` の実効値を読みます。`openai_base_url` が空なら組み込みの接続先は公式ホストです。環境変数 `OPENAI_BASE_URL` の上書きも確認します。

### Antigravity を起動する場合

1. CLI の `settings.json` と起動時の `--settings` を照合します。`modelProvider` が `"gemini"` なら Gemini API を直接使うため、起動環境で `GEMINI_API_KEY` の有無だけを確認します。Google Cloud を使う場合は `AGY_ADC_AUTH` によるアプリケーションのデフォルト認証情報（ADC）の利用、`gcp` 設定、`GOOGLE_CLOUD_PROJECT` と `GOOGLE_CLOUD_LOCATION` を確かめます。ADC の課金先は認証情報の `quota_project_id`、環境変数 `GOOGLE_CLOUD_QUOTA_PROJECT`、サービスアカウントで利用できるメタデータサーバーのプロジェクト ID の順に確認します。最初に得られる値で判断します。Google アカウントでログイン済みの場合も、実際に選ばれる方式と課金条件を確認します。[Google の認証手順](https://antigravity.google/docs/cli/install/)・[Google Cloud の ADC 設定](https://antigravity.google/docs/enterprise/)
2. 起動環境の `GOOGLE_GENAI_USE_VERTEXAI`・`GOOGLE_GENAI_USE_ENTERPRISE` と、選択した API の接続先を上書きする `GOOGLE_GEMINI_BASE_URL`・`GOOGLE_VERTEX_BASE_URL` を調べます。追加モデルの `customModelsConfig` とプロキシの指定も確かめます。企業ゲートウェイの接続先は `AGY_LLM_GATEWAY_URL` で指定できます。管理端末では管理者が配備した `admin_settings.json` の設定が環境変数より優先されるため、そこに指定されたゲートウェイも確認します。接続先のホストだけを取り出し、利用する公式サービスと承認済みの宛先に照合します。認証方式・接続先・課金条件を特定できない場合は委譲を保留します。[企業ゲートウェイの設定](https://docs.cloud.google.com/gemini/enterprise/docs/ai-developer-tools/connect-enterprise-gateway)・[CLI の設定一覧](https://antigravity.google/docs/cli/reference/)・[Google Gen AI SDK の接続先設定](https://github.com/googleapis/go-genai/blob/main/client.go)

## 実行記録への追記

各 CLI の起動手順は `agent-run-record.sh` で `${XDG_STATE_HOME:-$HOME/.local/state}/agent-runs` にモデル、所要時間、終了状態などを保存します。プロンプトや応答本文は保存しません。司令塔の書込権限を使い、必要なら Claude は記録の呼出しだけ Bash の通常の承認を、Codex は当該コマンドの昇格を求めます。トークン数・API 換算額・他のセッションでも変化する契約残量は分けて扱います。

各 CLI が返した `RUN_RECORD` は、司令塔が採否と実検証の結果で更新します。`verification` は実検証の `passed` / `failed` か、未確認なら null です。`adopted_findings` は採用した指摘数、`rework_count` はその担当の受入・レビュー後に修正を戻した回数です。未確認の件数を 0 と書きません。追加修正・再レビューも実行ごとに記録します。

割当前後に取得した枠は、`QUOTA_OBSERVATIONS` という一時 JSON ファイルにまとめます。形は `{"codex":{"before":null,"after":null},"claude":null}` とし、取得できた箇所だけ、helper の観測時刻・status・ウィンドウ・リセット日時を含む結果で置き換えます。Claude は、正式に受領した値と観測時刻がある場合だけ同じ before / after 構造へ入れます。観測が一方だけなら、もう一方は null のままにし、追加取得のためだけにモデルを呼びません。これを `rate_limits` に保存し、単一の仕事の正確な消費へ換算しません。

次は、数値と判定を確認済みの場合の追記例です。変数を実結果で設定し、記録と同じ許可経路で実行します。未確認の値には JSON の null を渡します。元の数値も保持します。

```sh
RECORD_UPDATE=$(mktemp "${RUN_RECORD}.XXXXXX") || exit 1
jq -c --slurpfile quota "$QUOTA_OBSERVATIONS" --argjson verification "$VERIFICATION_JSON" --argjson adopted "$ADOPTED_FINDINGS" --argjson rework "$REWORK_COUNT" '.verification = $verification | .adopted_findings = $adopted | .rework_count = $rework | .rate_limits = $quota[0]' "$RUN_RECORD" > "$RECORD_UPDATE" || { rm -- "$RECORD_UPDATE"; exit 1; }
mv "$RECORD_UPDATE" "$RUN_RECORD"
```
