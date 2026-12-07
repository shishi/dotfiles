# Antigravity で pstack を使う

この表は上流の [Claude Code 用の読み替え表](https://github.com/cursor/plugins/blob/ee0b0d82edfc0b352f78943a4703b7866d0f98e6/pstack/docs/harness/claude-code.md) と同じ Cursor 名を扱います。配備先を表す `<pstack>` は `~/.gemini/config/plugins/pstack` です。

## 担当とモデル

実装・設定・執筆・テストの作成や編集を含む `Task` は、最上位の Antigravity が `agent-delegation` に従って Codex (Astra / xhigh) または Claude Code (Opus / medium) に渡します。Herdr Core 内では子端末を使います。両 CLI が使えない場合は実作業を保留し、理由・試した経路・残件を報告して利用者の判断を待ちます。agy が直接編集するのは利用者が明示した場合だけです。受託者は別 CLI が必要な作業を司令塔に返します。

`review-gate` では利用枠の少ない agy を除外し、Claude CLI (Opus / high) と Codex CLI (Astra / xhigh) が全観点を独立して確認します。モデルが使えない場合は Claude は Fable / high、Codex は Sol / high を使います。両系統の結果がそろうまで未通過です。以下のツールや上流のモデル指定を使う場合にも、この担当と推論量を優先します。

| Cursor の指定 | Antigravity での操作 |
|---|---|
| `Task`、`generalPurpose` | 読み取り調査・確認を別担当に渡すときは `invoke_subagent`。新しい役割が必要なら `define_subagent` で定義します。 |
| `poteto-agent`、`comment-sicko` | 役割本文は `<pstack>/agents/<役割名>.md`。変更を伴う仕事ではこの本文と `<pstack>/skills/poteto-mode/SKILL.md` の実パスを委譲先 CLI に渡します。 |
| `readonly: true` / `readonly: false` | 読み取り担当には読み取りツールだけを許可します。書き込みには上の委譲先と権限を使います。 |
| `environment: "cloud"`、`cloud_base_branch` | 指定の基準ブランチまたは commit を起点に、担当専用の worktree で実行します。`environment: "local"` は現在の作業場所です。 |
| `run_in_background: true`、`resume`、`file_attachments` | 実行中の担当への追記は `send_message`、別 CLI は同じ子端末で結果を受け取ります。資料は担当から読めるパスで渡します。 |
| `claude-*`・`gpt-*`・`gemini-*`・`grok-*`・`auto`・`inherit-parent` | Cursor のモデル名はそのまま渡さず、実作業・独立レビューは上の組合せを使います。内部の調査担当には agy が受け付けるモデルを使い、親と同じ指定なら継承します。 |
| `pstack-models.mdc`、`setup-pstack` | 役割別の設定は `~/.gemini/config/pstack-models.md` に保存し、担当選定時に読みます。実作業と独立レビューの指定は上記に従います。 |

## ツールとパス

| Cursor | Antigravity |
|---|---|
| `AskQuestion`、todolist | 利用者への質問は `ask_question`、工程の更新は `update_steps`。 |
| `Bash`・`Read`・`Edit`・`Write`・`WebSearch` | `run_command`・`read_file`・`edit_file`・`write_file`・`search_web`。ファイル変更の担当は上記に従います。 |
| `Grep`、`Glob` | `run_command` で `rg`、`rg --files` を使います。 |
| Run another pstack skill (`/name`) | `<pstack>/skills/<name>/SKILL.md` を開いて手順に従います。 |
| `.cursor/skills/`、`~/.cursor/plugins/`、`.cursor-plugin/plugin.json` | プロジェクトの skill は `.agents/skills/`、個人の共有 skill は `~/.agent-shared/skills/`。プラグインは `~/.gemini/config/plugins/` にあり、直下の `plugin.json` を読みます。 |
| `.cursor/rules/`、常時適用する指示 | 共有の `~/.gemini/config/AGENTS.md` と固有の `~/.gemini/config/GEMINI.md` を読みます。 |
| 上流の pstack へのリンク | 同梱の skill・ガイド・README は `<pstack>` 配下のファイルから読みます。 |
| `agent-transcripts` | `agy conversations list` で対象の会話を識別します。本文が必要なら、その会話で利用できる記録を確認します。 |

## Cursor-only features

Cursor Automations、Bugbot の起動または Cursor cloud agent 固有の画面が必要な工程は、利用できる代替と残る制約を報告します。PR の作成・既存のレビューコメントの確認には、対象の Git ホスティングサービスの CLI を使います。
