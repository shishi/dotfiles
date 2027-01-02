# 設定を配備する

リポジトリのルートで次のコマンドを実行します。

```sh
bash setup.sh
```

Windows の PowerShell では次のコマンドを使います。Git Bash を自動で見つけ、同じ `setup.sh` を実行します。

```powershell
powershell -ExecutionPolicy Bypass -File setup.ps1
```

初回も、古い配置から移行するときも、リンクが切れたときも同じコマンドを使います。PowerShell で `bash setup.sh` と入力すると、Git Bash ではなく WSL の `bash` が起動することがあります。正しいリンクはそのまま使います。別の内容のファイルやディレクトリが配備先にある場合は、置き換える前に `.back` に退避します。既存の退避は上書きしません。

`XDG_CONFIG_HOME` と `CLAUDE_CONFIG_DIR` で指定した保存先は、リンクでもそのまま使います。個別の設定を置くアプリの親フォルダーが誤ったリンクの場合、リンクを退避して端末の状態を実フォルダーに引き継ぎます。親や祖先を指す場合は上位の内容をコピーしません。

Claude Code の `CLAUDE_CONFIG_DIR` や Codex の `CODEX_HOME` が標準の設定先と異なる場合も、セットアップは標準と指定先の両方で旧版の kata と pstack の登録を解除し、[共有の手順書](agents.md#作業ワークフロー)を渡す起動フックを登録します。Codex の設定先に既存の `config.toml` がある場合は Python 3.11 以降が必要です。Codex で新しく登録したフックは `/hooks` から内容を確認して信頼してください。

Scoop が Herdr App の `current/data` を `persist/herdr-app/data` に接続しているときは、そのリンクを残して保存先に配備します。

## フォルダー全体を共有する設定

fish・Neovim・Helix・WezTerm はフォルダー全体をリンクします。macOS と Linux では Ghostty も同様です。Emacs の設定は別のリポジトリ全体をリンクします。

[共有 skill](agents.md#共有する-skill-を追加変更削除する) は `agent-shared/skills/` に置きます。標準の配置では Claude Code と Codex がこのフォルダー全体を使います。OpenCode と Antigravity も共有の kata を読みます。フォルダー全体を共有していれば、追加・更新・削除に再配備は不要です。

## 個別にリンクする設定と理由

| 配備先 | リンクするもの | 親フォルダーを共有しない理由 |
|---|---|---|
| ホーム直下 | Vim・Git・Homebrew・Ruby・npm の設定 | ホームには設定以外の個人ファイルもあります。Git の設定は OS ごとに選びます。 |
| Nushell | `config.nu`、`env.nu` | 同じ場所にコマンド履歴が保存されます。 |
| Windows の Noctty | Windows 用と共通の Ghostty 設定 | セッション情報、ロック、クラッシュ記録が同居します。 |
| Hunk | `config.toml` | 既存の状態ファイルと利用者が導入した拡張を保持します。 |
| Herdr Core | `config.toml` | Windows と Unix で起動シェルが異なります。端末のテンプレートも残します。 |
| Linux の systemd | `herdr-env.conf` | 同じサービスに対する利用者のほかの設定も読み込ませます。 |
| [Herdr App](herdr-app.md) | OS 別の設定とキー割当、各 mod のソースと定義 | アプリがレイアウトや接続状態を書き込みます。mod の隣にも型定義やビルド結果が置かれます。 |
| Claude Code、Codex | 設定ファイルと共通指示。エージェント定義や共有 skill はフォルダー単位 | 認証情報、会話、キャッシュを端末に残します。専用の skill がある場合は[共有の例外](agents.md#共有する-skill-を追加変更削除する)があります。 |
| OpenCode | 設定と共通指示。エージェント・プラグイン・skill はフォルダー単位 | `service.json` などの端末設定を保持します。 |
| Antigravity | CLI 設定、共通指示、skill とフックの登録。フックとレビュー担当のプラグインはフォルダー単位 | CLI とアプリの保存先が異なります。履歴、非公開の MCP 設定、別のプラグインを保持します。 |
| `~/.agent-shared/` と互換用の `~/.agents/` | `skills/`、`bin/`、`hooks/` | 個人記憶と開発メモ、作業履歴を端末内の [2 つの SQLite DB](memory-sqlite.md) に保存します。`~/.agents/` に利用者のファイルがなければ親ごと共有します。 |

Git のフックは既存のフックも実行するため、[インストール用スクリプト](../agent-shared/bin/install-dotfiles-hooks.sh) で配備します。
