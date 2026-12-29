# SQLite で個人記憶と作業履歴を保存し、端末間で同期する

各端末で独立した DB を使います。個人記憶と作業履歴は別々の SQLite ファイルに保存します。以下は dotfiles のルートから実行します。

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

各端末で上記の Python を `python3` として使えるようにしてから、次のコマンドを実行します。

```sh
bash setup.sh
```

Windows の PowerShell から実行する場合は[設定を配備する](setup.md)のコマンドを使います。

初回は非公開の記憶リポジトリがなければ取得します。Git の認証が必要です。既存のリポジトリでも取得先と送信先を確認してから最新の `origin/main` を取得します。手元の `main` が古ければ早送りで更新します。未保存の編集や未同期のコミットがあれば移行を中止します。履歴の控えは `~/.local/state/agent-memory/pre-switch-<版>.bundle` に残します。移行したリポジトリへの旧リンクを外し、以後は個人記憶の読み書きに SQLite を使います。端末間で自動同期するのは、[定期同期](#ssh-で定期的に同期する)を設定した場合だけです。

開発コンテナー（`REMOTE_CONTAINERS=true` または `/.jbdevcontainer` が存在）では移行と収集を省きます。

通常の端末では初回の収集と自動起動の登録も行います。Linux と WSL では systemd のユーザーサービスとタイマーが必要です。macOS はログイン中のユーザーの LaunchAgent を使います。Windows は同じ Python に付属する `pythonw.exe` をタスクスケジューラに登録します。再実行しても移行済みの DB と収集の開始時刻は維持します。登録に失敗したときは原因を解消して同じコマンドを再実行してください。

### 手動で移行する場合

移行元の `main` に未保存の編集や未同期の変更がないことを確認します。保存処理を終えてから、非公開の場所に全履歴の控えを作ります。作業中のほかの端末も含め、以後の個人記憶は端末ごとに独立します。旧 Git との自動同期は止まります。履歴用の `sync` は個人記憶 DB を同期しません。自動収集の開始時刻、作業先、会話の親子関係などの収集管理情報も端末内に残ります。

```sh
umask 077
mkdir -p ~/.local/state/agent-memory
git -C ~/.agent-shared/memory status -sb
git -C ~/.agent-shared/memory bundle create ~/.local/state/agent-memory/before-adopt.bundle main
git -C ~/.agent-shared/memory bundle verify ~/.local/state/agent-memory/before-adopt.bundle
python3 agent-shared/bin/memory-sqlite adopt ~/.agent-shared/memory
python3 agent-shared/bin/memory-sqlite status
```

`primary` が `true` で、版・ファイル数・決定数が移行元と一致することを確認します。`adopt` は現在の確定版を `~/.local/state/agent-memory/personal.sqlite3` に保存し、照合後に `personal.active` を作ります。移行前の履歴は控えに残ります。以後は起動と検索、決定と文書の更新にこの DB を使います。記憶用の Git リポジトリとホームの旧リンクは不要です。プロジェクトの判別には作業先の Git 設定を使います。

## 個人記憶を端末間で同期する

各端末で移行を終えたら、同じ非公開フォルダーを指定して手動で同期できます。対象は全プロジェクトを含む個人記憶の全文です。会話やツールの履歴は[作業履歴の同期](#同期と競合の解消)で別に扱います。

### 共有先を選ぶ

本人の端末だけが読み書きできる既存のフォルダーを使います。圧縮した文書は暗号化されません。共有先を書き換えられる人は、次の会話で参照する記憶も変更できます。

全端末が同じファイルを直接読み書きできる場所を選びます。端末ごとにコピーを作ると、同時に編集した内容を失うおそれがあります。SQLite ファイルは各端末に置いたままにします。

macOS と Linux では、各端末で自分が所有者として認識される必要があります。共有先とその中のディレクトリは権限を `700`、ファイルは `600` にします。Windows では共有先のアクセス許可を本人に限定してください。

### 変更を交換する

次の `/path/to/exchange` は、各端末から見た共有先のパスに置き換えます。2 台なら A、B、もう一度 A の順で実行します。最後に A が B の変更を取り込みます。

```sh
python3 agent-shared/bin/memory-sqlite sync-personal /path/to/exchange
```

`current` が `true` なら端末と共有先の文書が一致しています。`false` なら未同期の変更があります。共有先には `personal/latest.zst` だけを書き出します。旧形式の交換ファイルがある場合は、先に各端末の内容を照合して、新しい空の共有先で同期してください。

初回は移行時の内容を基準にします。以後は前回一致した内容と比較し、片方だけが変更した文書を取り込みます。削除も反映します。

受信だけを行うには `sync-personal` に `--receive-only` を付けます。端末だけの変更は次の送信まで手元に残します。競合を解決する際も受信だけに限る場合は `--resolve` と併用してください。

### 同じ文書の異なる変更を解決する

両方で同じ文書を別々に変更した場合や、片方で削除してもう片方で編集した場合は同期が止まります。初回に共通の移行元を確認できない場合は、内容の異なる全文書が確認対象になります。

別々の文書でも、統合すると名前や決定の識別子が重複する場合は、差のある全文書を確認します。たとえば `Notes.md` と `notes.md` は同じ名前として扱います。残す方に必要な内容をまとめ、もう一方には `null` を指定してください。両方を別の文書として残すには、先に端末で片方を改名して索引も直し、もう一度同期します。フォルダー名は大文字と小文字の表記をそろえてください。Windows で使えない文書名は、同期前に端末で変更してください。

次のコマンドは競合した文書の全文を表示します。非公開の端末で実行してください。

```sh
python3 agent-shared/bin/memory-sqlite sync-personal /path/to/exchange --conflicts
```

`conflicts` の各文書について、端末の `local` と共有先の `shared` を見比べます。`null` は文書がないことを示します。所有者だけが読める場所に UTF-8 の JSON ファイルを作り、表示された `base` をそのまま写します。`changes` に競合した全パスと採用する全文を指定します。削除するパスには `null` を指定します。

```json
{
  "base": "表示された値",
  "changes": {
    "example.md": "両方の変更を反映した全文\n"
  }
}
```

macOS と Linux では解決用のファイルも権限を `600` にします。作成したファイルを指定して同期します。確認中に版が変わった場合は、再度 `--conflicts` で内容を確認してから作り直してください。

```sh
python3 agent-shared/bin/memory-sqlite sync-personal /path/to/exchange --resolve /path/to/resolution.json
```

## SSH で定期的に同期する

個人記憶の全文と、両端末にある全プロジェクトの作業履歴を同期します。新しいプロジェクトも初回の記録から同期対象になります。

SSH で接続する側の `~/.config/agent-memory/sync.json` に `peer`（SSH の接続先）、`id`（接続元ごとに異なる識別子）、`job`（登録名）を指定します。このファイルは Git に含めません。接続を受ける側にこの設定は要りません。接続前にホスト鍵とログイン先を確認し、初回は両端末の個人記憶をそろえてください。

Windows と macOS では `setup.sh` が接続元のジョブをログイン時と 5 分ごとに実行するよう設定します。ジョブは `~/.agent-shared/bin/memory-sync` を、接続先でも同じディレクトリのコードを使います。各端末で dotfiles を更新すると、次回の実行からその版を使います。同期プログラムを別にコピーする必要はありません。

個人記憶が一致していれば `current`、未同期なら `outdated` と記録します。作業履歴の送受信件数と検査で保留した件数は `~/.local/state/agent-memory/sync/sync.log` で確認できます。保留分があるときも、ほかの記録の同期を続けて終了コード 1 を返します。

## 作業履歴の収集を始める

以下は手動で設定する場合の手順です。`setup.sh` が成功した端末では不要です。

```sh
python3 agent-shared/bin/memory-collector enable
python3 agent-shared/bin/memory-collector once
python3 agent-shared/bin/memory-collector status
systemctl --user enable --now "$HOME/.agent-shared/bin/memory-collector.service" "$HOME/.agent-shared/bin/memory-collector.timer"
systemctl --user is-active memory-collector.service memory-collector.timer
```

最初の `enable` が開始時刻を記録します。それ以降に始まる新しい会話から収集します。以前から開いている会話とその子は、再開しても対象外です。再度 `enable` を実行しても開始時刻は変わりません。

最後の 2 行は systemd を使う Linux 用です。ユーザーサービスが起動時から 60 秒ごとに読みます。前回の処理が続いている場合は終了を待ちます。手動で監視する場合は `python3 agent-shared/bin/memory-collector watch` を同じ利用者で起動します。サービスだけを止めると、タイマーが約 60 秒後に起動し直します。全体を停止するときは Linux では `systemctl --user disable --now memory-collector.timer memory-collector.service`、端末で起動した場合は Ctrl+C を使います。

収集対象は Codex と Claude Code の親子の会話ログ、OpenCode のセッション DB、Antigravity CLI の全文ログです。発言、進捗、ツールの呼び出しと結果を取り込みます。作業先では `docs/evidence`、`.agents/plans`、`docs/kata` を読みます。`docs/superpowers` と `doc/superpowers`、`docs/plans`、`.handoff.md` も対象です。Claude Code と Codex の計画に加え、状態ディレクトリの `agent-notes` と `kata-research` も読みます。`spec.md` と `acceptance.md` がそろった `notes/stage-*` の資料と検証結果も収集します。収集先は、有効化後に始まった会話の作業先に限ります。作業先で最初の対象会話が始まった後に作成された資料を、更新ごとに全文保存します。既存資料への追記や、作成時刻を取得できないファイルは除外します。有効化時に既存資料のパスのハッシュを記録し、同じ場所に別ファイルを移して保存した場合も除外します。未登録の作業先では、通常の起動フックが最初に既存資料を確認します。起動フックを通らない作業先や、既存の収集 DB にこの機能を初めて適用するときは、最初の確認までに作られた資料も除外します。

資料に問題があるときは `memory-collector pause-materials` で資料だけを止め、`memory-collector resume-materials` で再開します。会話とツール結果は収集を続けます。`status` の `materials` が `paused` の間は、未処理件数に資料を含みません。

`agent-notes` は Markdown の冒頭の YAML または JSON の `cwd` に作業先の絶対パスを指定できます。同じ作業先で古い会話に追記があったときは、次の新しい親会話が始まるまで、会話 ID が分からない資料を除外します。古い会話のツールが実行中なら、終了後に始まる親会話から収集を再開します。独立したメモには対象の会話 ID を `session_id` で示すか、対象の作業先を指定します。その他の場所は `~/.config/agent-memory/materials.json` に `[{"cwd":"~/work/demo","path":"~/other/summary.md"}]` のように登録します。kata の実行記録は専用の検索 `python3 agent-shared/bin/memory-sqlite --project kata search --all 検索語` で参照できます。

秘密情報の疑いがある記録は保存しません。非公開の推論、内部状態、添付バイナリも対象外です。秘密の検査は既知の形式に限られます。収集前に消えた記録や上書きされた内容は復元できません。

`status` の `records` は保存済みの種類別件数、`skipped` は秘密情報の疑いで除外した記録数、`excluded` は対象外のファイル数です。`pending` は更新のある未収集のファイル数です。`failed` が 0 以外なら `errors` で対象と原因を調べ、修正後の収集で再確認します。サービスの稼働は別に確認します。

履歴を読み込んでよい環境では、移行後に既定の履歴 DB があれば入力時に同じプロジェクトの抜粋を返します。識別できなかった資料は自動では渡しません。履歴をモデルに渡さない環境では `AGENT_HISTORY_DB` を空文字列に設定してから起動してください。OpenCode のモデル別の制限も引き続き適用されます。

## 個人記憶を復旧する

```sh
python3 agent-shared/bin/memory-sqlite --db ~/.local/state/agent-memory/personal.sqlite3 backup ~/personal-backup.sqlite3
python3 agent-shared/bin/memory-sqlite revisions
python3 agent-shared/bin/memory-sqlite restore <戻したい版> --base <現在の版>
```

バックアップの出力先には新しいファイル名を指定します。復元は過去の内容を新しい版として保存します。読み取り不能なら書き込みを止め、破損した DB と付随ファイルを別の非公開ディレクトリに保全します。検証済みのバックアップを `personal.sqlite3` として所有者だけが読み書きできる状態で戻します。`personal.active` が欠けている場合は同じ権限で空ファイルを作り、`status` で版を確認してから再開します。

## 移行前の端末で Git と SQLite を併用する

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

入力中のかぎ括弧内の語、漢字・カタカナの連続、英数字の識別子から長い順に最大 3 語を選びます。該当する語がなければ入力全体で検索します。同じプロジェクトから最大 3 件の抜粋を参考資料として渡します。同じ語に一致する場合は作業資料を優先し、時刻がない資料どうしは登録の新しい順に並べます。1 秒以内に取得できない場合は従来の記憶検索を続けます。無効化するには変数を空文字列にして新しい会話を始めます。過去の記録は現在の指示や承認に使いません。

## 同期と競合の解消

```sh
python3 agent-shared/bin/memory-sqlite --project demo decide style
python3 agent-shared/bin/memory-sqlite --project demo heads style
python3 agent-shared/bin/memory-sqlite --project demo sync ~/exchange
```

`decide` は標準入力から本文を読みます。入力後は Unix では Ctrl+D、Windows の端末では Ctrl+Z と Enter で終了します。`heads` で現在の候補を確認できます。

`sync` は信頼できる端末だけが読み書きできる共通の交換フォルダーを指定して各端末で実行します。受信してから未共有分を書き出します。相手が書き出した後に再実行します。各プロジェクトの全履歴を `latest.zst` にまとめます。初回に旧形式のファイルを取り込むため、先に全端末のコマンドを更新してください。圧縮は暗号化ではありません。秘密情報の検査は既知の形式に限られます。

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

出力先には新しいローカルファイルを指定します。バックアップには全プロジェクトの履歴が含まれます。復旧時は収集と同期を止め、バックアップを新しいパスにコピーします。`--db` と `AGENT_HISTORY_DB` をそのパスに切り替え、復旧後の記録を確認してから収集を再開します。
