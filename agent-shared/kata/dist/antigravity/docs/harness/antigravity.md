# Antigravity で kata を使う

上流の [Claude Code 用の読み替え表](https://github.com/cursor/plugins/blob/ee0b0d82edfc0b352f78943a4703b7866d0f98e6/pstack/docs/harness/claude-code.md) にある Cursor の指定を、Antigravity では次のように読み替えます。`<kata>` は配備先の `~/.gemini/config/plugins/kata` を指します。

## 担当とモデル

最上位の Antigravity は `agent-delegation` に従い、各 `Task` を外部の Codex CLI (既定は Astra / xhigh) または Claude Code CLI (既定は Opus / medium) に委譲します。作成・編集・読み取り調査・確認・受入・検証が対象です。`arena` の cross-judge（設計案の比較に限る）にもこのいずれかを割り当てます。敵対的なレビュー役は置きません。担当者は依頼された判定を自分で行い、別 CLI が必要な作業は司令塔に返します。

初回から両系統に独立レビューを依頼するのは `review-gate` だけです。Claude CLI (Opus / high) と Codex CLI (Sol / high) にそれぞれ spec-scope・correctness の両観点を依頼します。片系統の許容候補が尽きた場合は、`review-gate/references/recovery.md` に従って他方の CLI が全観点を独立に確認すれば通過できます。両 CLI とも使えないか、個別依頼で必須の系統を欠く場合は未通過です。Antigravity はレビュー担当とその代替先から除外します。

kata の各 playbook や skill が司令塔自身に求める調査・再現・成果物の作成・設定ファイルの保存と読み戻し・検証も、Antigravity は実作業を外部の Codex CLI または Claude Code CLI に委譲します。たとえば `bug-fix` の再現操作、`arena` の採用案の統合と検証、`setup-kata` の設定の保存と確認が該当します。Antigravity が担うのは、条件・採用案・設定値の決定と、返された結果の判定です。

`<kata>/docs/harness/workflow.md` の「Start a delegate」は、Antigravity では役割と分岐を次のように分けて扱います。

役割別の設定は Antigravity の `~/.gemini/config/kata-models.md` から読みます。`workflow.md` の `parent CLI`'s `kata-models.md` は Antigravity のこのファイルを指し、委譲先の Codex CLI や Claude Code CLI 側の設定には読み替えません。

`policies/models.json` の `harness: "inherit"` と、`workflow`・`arena`・`swarm` などで委譲先を選ぶときの継承や `native` 扱い (`native kata agent on this CLI` など) は、Antigravity 自身にも `<kata>/agents` の役割を組み込みサブエージェント (`invoke_subagent` など) にも割り当てません。常に `workflow.md` の `another CLI`・`other CLI` の経路として、外部の Codex CLI (`codex`) または Claude Code CLI (`claude`) を起動します。`workflow.md` の `native` 向けの分岐、つまり Arena の候補と judge で引数を省く分岐と、Codex・Claude Code 内の子の表を使う分岐は Antigravity には適用しません。

Opus・Sol・Astra・Fable などのモデル指定は、外部の Claude Code CLI か Codex CLI を起動するときに渡すモデルを指します。Antigravity 自身のモデル選択や組み込みサブエージェントの指定としては扱いません。

`kata-agent` と `comment-sicko` には、該当する役割定義 `<kata>/agents/<役割名>.md` と `<kata>/skills/kata-mode/SKILL.md` の実パスを渡します。

`setup-kata` では、Antigravity が役割別の設定値を決め、外部の Codex CLI または Claude Code CLI に `~/.gemini/config/kata-models.md` への保存と読み戻しを委譲します。Antigravity は担当を選ぶときにこのファイルを読みます。上流のモデル名 (`claude-*`・`gpt-*`) を含め、モデル指定は後述の優先順位で外部 CLI の委譲先と推論量に解決します。`auto`・`inherit-parent` の項目は、モデル・推論量ごとに選んだ外部 CLI の既定値へ解決し、起動引数として明示的に渡します。`workflow.md` が他の CLI 向けに定める、引数を省いて継承させる経路は使いません。`gemini-*`・`grok-*` など対応する外部 CLI がない値は利用できない割当として報告し、利用者が承認した代替がある場合にだけ切り替えます。

| Cursor の指定 | Antigravity での対応 |
|---|---|
| `Task`、`generalPurpose` | Codex または Claude Code |
| `poteto-agent`、`comment-sicko` | 役割定義と skill (`kata-agent`、`comment-sicko`) |
| `model` | 担当別のモデル |
| `pstack-models.mdc` | `kata-models.md` |

## 権限と作業場所

`readonly: true` の Codex は `-s read-only` に `--config features.apps=false --config features.plugins=false --config 'mcp_servers={}'` を加えて起動します。`AGENTS.md` と共有 skill を保ち、コネクターと MCP サーバーを無効にします。プラグインが提供する MCP サーバーも対象です。

Claude Code の読み取り調査には `--permission-mode dontAsk --tools Read,Grep,Glob --strict-mcp-config` を使います。`<kata>` の資料や比較対象の worktree が作業ディレクトリ外にある場合は、必要なディレクトリだけを `--add-dir` で渡すか、必要なファイルを担当が読める場所に用意します。対象を編集せずに実操作や計測をする場合は、`agent-delegation` の Claude 向け手順に従い、承認範囲に合わせて Bash の許可を絞ります。

`readonly: false` でも委譲先は同じです。`agent-delegation` に従って担当に必要な書き込み権限を渡します。MCP が必要な作業では接続先とツールを必要最小限に絞ります。

| Cursor の指定 | Antigravity での対応 |
|---|---|
| `readonly: true` | 読み取り専用 |
| `readonly: false` | 担当範囲への書き込み |
| `environment: "cloud"` | 担当専用の worktree |
| `cloud_base_branch` | worktree の起点となるブランチか commit |
| `environment: "local"` | 現在の作業場所 |

## 依頼の継続と結果の回収

並列の `Task` と pstack の `swarm` 工程では、Herdr Core の担当別の子端末で委譲先の CLI を起動します。必要に応じて worktree を分けます。Core の外では複数のコマンドを使います。

起動したプロセスを保ったまま指示を追記する場合は、最初から Herdr Core の子端末で委譲先の CLI を対話モードで起動します。同じ子端末に `hc send` で追記します。非対話の `codex exec` や `claude -p` で開始した担当へ訂正する場合は、結果を回収するか停止を確認します。その後、新しい依頼に訂正内容とそれまでの成果を含めて引き継ぎます。

Antigravity の組み込みの `invoke_subagent`・`define_subagent`・`run_workflow`・`swarm` は利用者が明示したときだけ使います。別 CLI に同等の機能がない画像生成 (`image-generator`) だけは例外です。`send_message` は利用者が明示した組み込みサブエージェントへの追記に限ります。Antigravity が調査・作成・編集・確認・受入・検証を直接実行するのは、利用者が Antigravity 自身の直接実行を明示した場合だけです。それ以外で、依頼の条件を満たせる外部の Codex CLI・Claude Code CLI をいずれも使えない場合は委譲対象の作業を保留し、理由・試した経路・残件を報告して利用者の判断を待ちます。

`/how` など完成した本文を返す読み取り工程では、司令塔は依頼文で本文全体を求めます。`agent-delegation` の要約用 `schema.json` と JSON 形式の報告指示を外します。

非対話で完成した本文を返す場合に限り、司令塔は起動例の構造化報告用の終了判定と出力処理を次の手順に置き換えます。

Codex では `--output-schema` と構造化報告用の `jq` 判定を外します。CLI の終了コードが 0 で、`-o` で保存した最終応答ファイルが空でなければ、その内容を本文として受け取ります。

Claude Code では `--json-schema` と `.structured_output` 用の `jq` 判定を外します。CLI の終了コードが 0 なら、`--output-format json` の応答を `jq -er 'select(.is_error == false and .subtype == "success") | .result | select(type == "string" and length > 0)'` に渡します。`jq` が成功した場合だけ、取り出した文字列を本文ファイルに保存します。

途中訂正のため Herdr Core の子端末で対話モードを使う場合は、`-o` や `--output-format json` を指定しません。司令塔は子端末で起動した担当のセッション ID を控えます。訂正後のターンが完了したら、その ID と訂正内容が一致する会話記録から、そのターンの最終応答を全文取り出します。記録の場所は Codex が `~/.codex/sessions/`、Claude Code が `~/.claude/projects/` です。本文を会話へ返す工程では、司令塔が担当の出力を回収して提示するため、担当には読み取り権限だけを渡します。司令塔が自ら保存するのは、回収のための一時的な実行記録だけです。保存先が最初から分かっている場合は、承認された保存先へ書き込める作業場所と権限で担当を起動し、保存と読み戻しも任せます。読み取り専用の担当を起動した後に利用者がファイル保存も求めた場合は、その担当へ保存を追記しません。司令塔は確定した本文を、承認された保存先への書き込み権限を持つ別の保存担当へ渡し、保存と読み戻しを任せます。

| Cursor の指定 | Antigravity での対応 |
|---|---|
| `run_in_background: true` | 子端末または非対話実行の出力 |
| `resume` | 対話の継続または新しい依頼 |
| `file_attachments` | 担当が読めるファイルのパス |

## ツールとパス

`/name` が別の pstack skill を指すときは `<kata>/skills/<name>/SKILL.md` を開いて手順に従います。上流の skill・ガイド・README を参照するときは `<kata>` 配下のファイルを読みます。ファイルの作成・編集は委譲先が担当します。

プロジェクトの skill は `.agents/skills/`、個人の共有 skill は `~/.agent-shared/skills/` にあります。Antigravity は `~/.gemini/config/plugins/` にある各プラグインの `plugin.json` を読みます。常時適用する指示は `~/.gemini/config/AGENTS.md` と `~/.gemini/config/GEMINI.md` です。

`agent-transcripts` を参照するときは `agy conversations list` で司令塔の会話を特定します。外部担当の操作はその担当の実行記録を読みます。Codex は `--json` のイベント記録または `~/.codex/sessions/` の該当セッションを使います。Claude Code は担当のセッション ID に対応する記録を `~/.claude/projects/` から読みます。非対話では起動結果の `session_id` で特定できます。

| Cursor | Antigravity |
|---|---|
| `AskQuestion` | `ask_question` |
| todolist | `update_steps` |
| `Bash` | `run_command` |
| `Read` | `read_file` |
| `Edit` | `edit_file` |
| `Write` | `write_file` |
| `WebSearch` | `search_web` |
| `Grep` | `rg` |
| `Glob` | `rg --files` |
| Run another pstack skill (`/name`) | 同梱の `SKILL.md` |
| `.cursor/skills/` | プロジェクトの skill |
| `~/.cursor/skills/` | 個人の共有 skill |
| `~/.cursor/plugins/` | プラグインの配備先 |
| `.cursor-plugin/plugin.json` | 各プラグインの `plugin.json` |
| `.cursor/rules/` | 常時適用する指示 |
| 上流の pstack へのリンク | `<kata>` 内のファイル |
| `agent-transcripts` | 司令塔と外部担当の会話記録 |

## Cursor-only features

Cursor Automations、Bugbot の起動または Cursor cloud agent 固有の画面が必要な工程は、利用できる代替と残る制約を報告します。PR の作成・既存のレビューコメントの確認には、対象の Git ホスティングサービスの CLI を使います。

## kata のレビューと文脈

コードレビューは `review-gate` が担います。敵対的な問題探索は行わず、Spec と Correctness のレーンで判定します。`review-gate` が使えない場合は未通過として報告し、敵対的パネルへ戻しません。

`arena` は設計案の比較に限ります。重要なアーキテクチャ、API やインターフェイス、モジュール境界の選択で、候補は既定で 2 つです。同じ実装の競争、完成した実装同士の競争、レビューの競争、機械的な起動はしません。

子担当への文脈は `scoped` が既定です。依頼文に目的・範囲・仕様・受入条件・工程・関連 Principles・テスト要件を含め、不足するときは子が必要な資料を追加で読みます。`full` は kata-mode の本文全体を読む上流相当の供給です。

外部 CLI に渡すモデルと推論量は、依頼での明示指定 → `kata-models.md` の行 → `policies/models.json` の役割 → `agent-delegation` が定める外部 CLI の委譲先の既定の順に決めます。Principles の適用は `policies/principles.json` で切り替えます。

計測するときは `<kata>/docs/harness/workflow.md` の「Record the run」を読み、Antigravity の実行を `harness: "agy"` として記録します。
