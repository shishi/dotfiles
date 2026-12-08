# Claude Code の委譲とモデル選択

常用の司令塔は `fable` です。ユーザーが `opus` を選んだ回はその選択を維持します。

## Claude 内の子の選択

| 仕事内容・目的 | モデル | 推論量の初期値 |
|---|---|---|
| 複雑だが範囲が絞れた原因調査・実装 | `opus` | `medium`。必要なら `high` |
| 曖昧な設計・広い影響・矛盾の判断 | `fable` | `high`。親が Opus の回は Opus を基本とし、Fable の子が必要なら明示選択 |
| 独立レビュー | `opus`(親が Fable でも同じ) | `high`。狭い機械的照合のみ `sonnet` / `high` も選べる |
| 特定モデルの挙動検証 | 検証対象のモデル | 検証対象の推論量 |

- 起動時の `model` は定義ファイルの `model` より優先します。未指定時の既定モデルを選択手順の代わりにしません。組み込み `Explore`・`Plan` にも起動時のモデルを指定します。これらの既定動作は子の環境変数だけでは変わりません。
- モデルの優先順位は Claude Code 2.1.251 以降、起動ごとの `effort` は 2.1.292 以降を前提とします。実行版とモデルが対応する値を使います。一律上書きの `CLAUDE_CODE_SUBAGENT_MODEL_FORCE` と `CLAUDE_CODE_EFFORT_LEVEL` はこの使い分けには設定しません。
- レビュー担当 (spec-scope-reviewer・correctness-reviewer) は `model: opus` / `effort: high` を既定にします。Opus がモデル単位で利用不能なら起動時に `fable` へ上書きします(狭い機械的照合は上表の `sonnet` も可)。既存専門役の `model: opus` も起動時に上書きできます。モデル別に同じ役割を複製しません。
- gitleaks 実行やハッシュ集計だけを高性能レビュー役へ渡しません。
- 独立レビューの観点・起動条件・エンジン選択は `review-gate` を維持します。Codex へ送るレビューは Astra / xhigh、Claude 側は上表に従います。モデル選択を理由にレビューを省略しません。
