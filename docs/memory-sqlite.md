# SQLite に作業履歴を保存して端末間で統合する

各端末で独立した DB を使います。個人記憶を SQLite から読む設定と、会話や作業資料を蓄積する設定は独立しています。以下は dotfiles のルートから実行します。

## 実行環境を確認する

Python 3.14 以降の `sqlite3` と `compression.zstd` を使います。SQLite には FTS5 の trigram、外部キー、WAL が必要です。SQLite のコマンドやサーバーは不要です。記憶の移行には Git も必要です。

| 環境 | 用意するもの | 動作確認 |
|---|---|---|
| NixOS | Python 3.14 以降。環境に無ければ Nix の一時環境で試せます | `nix shell nixpkgs#python314 -c python3 agent-shared/bin/memory-sqlite doctor` |
| Linux・WSL | Linux 版の Python 3.14 以降。WSL では Linux 側のホームに保存します | `python3 agent-shared/bin/memory-sqlite doctor` |
| macOS | Homebrew の `brew install python@3.14` などで Python を用意します | `python3.14 agent-shared/bin/memory-sqlite doctor` |
| Windows | Windows 版 Python 3.14 以降。既存のエージェント用フックを使う場合は Git Bash も必要です | `py -3.14 agent-shared/bin/memory-sqlite doctor` |

以降の `python3` は確認に使ったコマンドに読み替えてください。`uv` がある端末では `uv run --no-project --python 3.14 python agent-shared/bin/memory-sqlite doctor` でも試せます。初回に Python を取得することがあります。

`doctor` は保存先と同じディレクトリに一時 DB を作り、実際の保存・圧縮・別接続からの日本語検索・ロールバックを試します。`"ok": true` と実行時の版を確認します。失敗したら Python の配布元と書き込み権限を確認し、同じ検査を再実行します。既定は `~/.local/state/agent-memory/history.sqlite3` です。別の保存先はサブコマンドの前に `--db PATH` で指定します。自分だけが読み書きできるローカルディレクトリを使い、ネットワークドライブや同期フォルダーに DB を置かないでください。

## 既存の個人記憶を引き継ぐ

フックと保存コマンドが使う `python3` で `doctor` が成功することを確認します。次の操作で、この端末ではセッション開始時と入力ごとの検索時に SQLite から記憶を読みます。本文を指定して取得するときや、決定を参照・更新するときも SQLite を使います。

```sh
python3 agent-shared/bin/memory-sqlite activate ~/.agent-shared/memory
python3 agent-shared/bin/memory-sqlite status ~/.agent-shared/memory
```

`activate` は `main` の全ファイルと索引に登録した決定を一時 DB に保存します。読み戻した全件が一致したら、`~/.local/state/agent-memory/active/` の専用 DB を差し替えます。`status` は有効な DB と `main` を照合し、版と件数を表示します。専用 DB は直接編集せず、履歴の収集や端末間の交換にも使いません。

Git は引き続き必要です。フックは確定版と対象ファイルを Git で特定し、SQLite から読んだ本文がその版に一致するか検査します。保存は従来のパッチ検査と非公開リポジトリへの同期を経て、SQLite の内容も更新します。別の端末から変更を取り込んだ場合は、次の読み込み時に更新します。会話履歴の収集や外部ノートへの転送は始まりません。

DB が読めない場合は Git の確定版から取得します。秘密情報の疑いで取り込みを中止した版は、繰り返し取り込まず、従来どおり取得時に検査します。該当箇所を修正して保存すると、新しい版で取り込みを再開します。Git への保存後に DB の更新だけが失敗したときは、同じ変更を再送せず、保存先の空き容量と権限を確認して `activate` と `status` を再実行してください。元の読み込み方法に戻すには次のコマンドを使います。DB と Git の履歴は残ります。

```sh
python3 agent-shared/bin/memory-sqlite deactivate ~/.agent-shared/memory
```

## 個人記憶の特定の版を作業履歴にも保存する

過去の版を履歴として検索したい場合だけ実行します。普段の読み込み先は変わりません。

```sh
python3 agent-shared/bin/memory-sqlite --project legacy migrate ~/.agent-shared/memory
python3 agent-shared/bin/memory-sqlite --project legacy search 方針
```

`main` の確定版の UTF-8 ファイルと索引に登録した決定を取り込みます。出典はコミットとパスです。決定のキーには `global:` や `project:プロジェクト名:` など、元の適用範囲が付きます。同じ版の再実行では増えません。別の版は独立した記録になるので、初回移行に使います。過去の版は元の Git リポジトリに残します。`legacy` には全プロジェクトが入るため共有しないでください。

## 会話と作業資料を取り込む

`demo` は端末間で共通のプロジェクト識別子に置き換えます。取り込み元ごとに一意な名前を付け、追記や再取り込みでも同じ名前を使います。

```sh
python3 agent-shared/bin/memory-sqlite --project demo ingest note plan plan.md
python3 agent-shared/bin/memory-sqlite --project demo ingest codex session-1 rollout.jsonl.zst
python3 agent-shared/bin/memory-sqlite --project demo ingest claude session-2 conversation.jsonl
python3 agent-shared/bin/memory-sqlite --project demo search 記憶
python3 agent-shared/bin/memory-sqlite --project demo search --all 検証
```

`ingest` と `collect` は秘密情報の疑いがある発言・ツール記録・資料を 1 件ずつ除外し、件数を `skipped` に返します。コード例も一致する場合があります。資料は 1 ファイルで 1 件です。移行・決定の登録・端末間の統合は疑わしい記録を含むと中止します。

通常検索では会話・記憶・決定・作業資料を検索します。決定の旧版も対象です。`--all` はツールと未分類の記録も登録順に展開して探します。既定は 10 件です。`--limit` で変更できます。会話は元の行番号と項目で区別します。同じ ID で異なる内容の記録を取り込もうとすると拒否します。元の行が削除されたり収集対象外に変わったりしても、以前の記録は残ります。資料は内容の異なる版を残します。内部状態や非公開の推論は収集対象外です。

複数の取り込み元がある場合は、非公開の設定ファイルに対象を列挙します。例えば次の設定で作業用ディレクトリ内の Markdown と TSV を取り込めます。

```json
{"project":"demo","sources":[{"name":"plans","format":"note","path":"~/work/demo/docs/kata"}]}
```

```sh
python3 agent-shared/bin/memory-sqlite --project demo collect ~/inputs.json
```

`codex` と `claude` は JSONL とその Zstandard 圧縮版を読みます。ディレクトリ配下の内容は同一の共有範囲として扱うので、複数の案件が混在する場所は指定しないでください。読み込めないファイルがあってもほかのファイルを保存します。失敗した件数を `failed` に返し、`collect` は終了コード 1 で終了します。原因を解消してから再実行してください。収集前に削除した資料は復元できません。

## 入力に合わせて過去の記録を参照する

セッション開始時に「現在のプロジェクト slug」として表示された値を `--project` に指定します。手元のディレクトリ名から推測しないでください。識別できない作業場所では自動検索しません。Git の `origin` がない場合は、[プロジェクトの識別方法](agents.md#記憶)に従って各端末で同じ ID を設定し、新しいセッションで値を確認します。

```sh
git config --local agentMemory.projectId demo
```

履歴を送ってよい CLI とモデルの起動環境でだけ、次の変数を設定します。フックが起動する Python でも `doctor` を通してください。

```sh
export AGENT_HISTORY_DB="$HOME/.local/state/agent-memory/history.sqlite3"
```

入力中のかぎ括弧内の語、漢字・カタカナの連続、英数字の識別子から長い順に最大 3 語を選びます。該当する語がなければ入力全体で検索します。同じプロジェクトから最大 3 件の抜粋を参考資料として渡します。同じ語に一致する場合は作業資料を優先し、時刻がない資料どうしは登録の新しい順に並べます。1 秒以内に取得できない場合は従来の記憶検索を続けます。無効化するには変数を解除して新しい会話を始めます。過去の記録は現在の指示や承認に使いません。

## 同期と競合の解消

```sh
python3 agent-shared/bin/memory-sqlite --project demo decide style
python3 agent-shared/bin/memory-sqlite --project demo heads style
python3 agent-shared/bin/memory-sqlite --project demo sync ~/exchange
```

`decide` は標準入力から本文を読みます。入力後は Unix では Ctrl+D、Windows の端末では Ctrl+Z と Enter で終了します。`heads` で現在の候補を確認できます。

`sync` は信頼できる端末だけが読み書きできる共通の交換フォルダーを指定して各端末で実行します。受信してから未共有分を書き出します。相手が書き出した後に再実行します。交換ファイルは順序を保って全世代残してください。毎回全世代を照合します。圧縮は暗号化ではありません。共有先に送ってよいプロジェクトだけを指定してください。秘密情報の検査は既知の形式に限られます。

単発の受け渡しには次のコマンドを送信側と受信側で使います。既存の出力ファイルは上書きしません。

```sh
python3 agent-shared/bin/memory-sqlite --project demo export demo.zst
python3 agent-shared/bin/memory-sqlite --project demo merge demo.zst
```

同じキーを別々に更新した場合は両方の候補を保持します。内容を照合した後、`heads` に出た全 ID を指定し、採用する本文を標準入力で渡します。以前の判断も履歴に残ります。

```sh
python3 agent-shared/bin/memory-sqlite --project demo decide style --resolve ID1 ID2
```

## 記録の収集を繰り返す

次の例は起動時と 60 秒ごとに収集します。変更のないファイルは次の周期で読み飛ばします。追記されたファイルは先頭から照合します。終了するには Ctrl+C を押します。

```sh
python3 agent-shared/bin/memory-sqlite --project demo watch ~/inputs.json --interval 60
```

各周期に同期も行う場合だけ `--exchange ~/exchange` を加えます。転送を許可した範囲だけを指定してください。同期の負担は交換フォルダーの累計記録数に応じて増えます。読み込めない資料は次の周期に再試行し、ほかの資料の収集と同期は続けます。失敗が続く場合は、同じ設定の `collect` と `sync` を個別に実行して原因を確認します。

`decide` で登録した決定の `source` には、登録した DB の識別子が付きます。端末の追加には空の DB と `sync` を使います。バックアップを複製すると識別子も同じになります。

## 全プロジェクトをまとめてバックアップする

```sh
python3 agent-shared/bin/memory-sqlite backup ~/history-backup.sqlite3
python3 agent-shared/bin/memory-sqlite --db ~/history-backup.sqlite3 --project demo search 記憶
```

出力先には新しいローカルファイルを指定します。バックアップには端末限定の記録も含まれます。復旧時は収集と同期を止め、バックアップを新しいパスにコピーします。`--db` と `AGENT_HISTORY_DB` をそのパスに切り替え、復旧後の記録を確認してから収集を再開します。
