# SQLite で個人記憶と作業履歴を保存し、端末間で同期する

各端末はネットワークに接続できない間も、次の 2 つの SQLite DB を読み書きできます。以下の例は dotfiles のルートから実行します。

| 端末内のファイル | 残す内容 | 取り出すタイミング |
|---|---|---|
| `personal.sqlite3` | 個人記憶と、プロジェクト別の開発メモ・非公開文書 | 起動時に全体方針とプロジェクトの記憶、各入力の判断前に関連する記憶。開発メモは必要なときに指定して取得 |
| `history.sqlite3` | 各プロジェクトの会話と操作の記録 | 過去の発言や操作を確かめる必要があるときだけ検索 |

同期するのは記録の内容です。ネットワーク上のファイルを SQLite で直接開きません。切断中の変更は手元に残り、接続が戻った後の同期で交換します。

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

初回は `~/.local/state/agent-memory/personal.sqlite3` に個人記憶を作ります。既存の保存先がない端末は、索引と全体方針、記録の書き方の 3 文書から始まります。他の端末に記憶がある場合は、[共有先から受信](#変更を交換する)できます。

既存の記憶リポジトリがある端末では、セットアップが移行元と接続先を確認します。Git の認証が必要です。保存が続いているとセットアップは止まります。保存の終了を待って再実行してください。未保存の編集や未同期のコミットがある場合、または移行元に食い違いがある場合は、内容を保全してから再実行してください。セットアップは `origin/main` の確定版を照合し、履歴の控えを `~/.local/state/agent-memory/pre-switch-<版>.bundle` に残します。移行元は設定した保存先を優先します。その保存先自体がない場合は、以前の配備先にあるリポジトリの取得先と送信先を調べます。どちらも別用途と確認できたものを除き、移行元が一つならそこを使います。移行候補が複数ある場合や、候補がなくても接続先やリンク先を確認できない場合は停止します。

移行時に、その端末の `personal.active` に移行元のパスとディレクトリの識別情報を記録します。セットアップは接続先と移行した版に加え、リンク先のディレクトリが移行元と同じかを確かめてリンクを外します。リンク先がすでになければ記録したパスと照合します。以前の版で移行し、`personal.active` が空の端末ではリンクを残します。同じ接続先と版の別コピーを区別できないためです。残ったリンクは個人記憶の読み書きには使いません。

`python3 agent-shared/bin/memory-sqlite status` で `primary` が `true` であることを確認します。版、ファイル数、決定数も照合します。`personal.active` と DB の片方だけ、または DB の付随ファイルだけが残る場合は[復旧手順](#個人記憶を復旧する)を確認します。再実行では既存の DB を使います。端末間で自動同期するのは、[定期同期](#両方の-db-をまとめて同期する)を設定した場合だけです。

開発コンテナー（`REMOTE_CONTAINERS=true` または `/.jbdevcontainer` が存在）では移行と収集を省きます。

通常の端末では初回の収集と自動起動の登録も行います。Linux と WSL では systemd のユーザーサービスとタイマーが必要です。macOS はログイン中のユーザーの LaunchAgent を使います。Windows は同じ Python に付属する `pythonw.exe` をタスクスケジューラに登録します。再実行しても移行済みの DB と収集の開始時刻は維持します。登録に失敗したときは原因を解消して同じコマンドを再実行してください。

### 旧保存先に接続できず、手元の確定版から移行する場合

SQLite に移行する前に限り、手元の `main` を指定して引き継げます。接続できない間は、他の端末に追加の変更があるか照合できません。使う版を確定できるまで移行を待ってください。未保存の編集や未同期の変更があれば、先に内容を保全して照合します。[中断した保存](#移行前の保存が中断していた場合)が残る場合も同様です。

Bash で `source_dir` を移行元の作業コピーに置き換えます。処理中は移行元を更新しません。`main` を選んでいて変更がないことを確認します。

```sh
source_dir=/path/to/checkout
git -C "$source_dir" status -sb
git -C "$source_dir" rev-parse refs/heads/main
```

自分だけが読み書きできる場所に、履歴の控えを作ります。Windows では保存先のアクセス許可も確認してください。

```sh
(
  set -e
  umask 077
  backup_dir=$(mktemp -d "$HOME/before-adopt.XXXXXXXX")
  echo "$backup_dir"
  git -C "$source_dir" bundle create "$backup_dir/memory.bundle" --all
  git -C "$source_dir" bundle verify "$backup_dir/memory.bundle"
  git -C "$source_dir" bundle list-heads "$backup_dir/memory.bundle" refs/heads/main
)
```

検証が成功し、表示された `main` の版が先ほどと一致したら移行します。`adopt` は手元の確定版を読み、接続先からは取得しません。

```sh
python3 agent-shared/bin/memory-sqlite adopt "$source_dir"
python3 agent-shared/bin/memory-sqlite status
```

`primary` が `true` で、`revision` が控えの `main` と一致し、文書数と決定数も移行元と一致することを確認してください。続けて `bash setup.sh` で残りの設定を配備します。移行後はこの DB を使います。接続が戻ったら[他の端末の記憶と照合](#個人記憶を端末間で同期する)してください。

### 移行前の保存が中断していた場合

セットアップは未完了の保存を検出すると、移行元を更新する前に止まります。次の手順は、個人記憶をまだ SQLite に移していない端末に限ります。

1. 作業中のセッションと保存処理を確認します。実行中なら終了を待ちます。保存処理の所有者や状態が不明なら、ロックや作業記録を移動・削除せずに確認を続けます。経過時間だけで終了と判断しません。
2. 保存処理が停止したことを確認してから、移行元を `.git` と未追跡の文書も含めて非公開の別の場所に複製し、ファイルを照合します。未完了の変更がすでに保存されていないか、移行元の文書と履歴で確認します。未保存の編集や未同期のコミットがあれば、内容を照合してから移行元を同期済みの状態に戻します。
3. エラーに表示された移行元の `.git` 内の記録を控えと照合します。書き込み途中で次の情報が欠けていれば、元のセッションと実行中のプロセス、控えの内容から対象と所有者を特定します。記録が欠けているだけでは停止したと判断できません。対象と所有者、停止を確認できた作業の記録だけを本人の承認範囲で非公開の場所に退避します。隠しファイルも含めて元の配置を保ちます。
   - `memory-write-jobs` と `memory-write-failed` では、保存予定の印に加えて入力・差分・ログを保管します。
   - `memory-write-state/handle.*` の `repo` と `token` が残っていれば、対応するロックの所有記録と照合します。保存の停止はセッションと実際のプロセスで確認します。
   - `memory-write-jobs.lock/pid` が残っていれば、処理を担当したプロセス ID を確認します。`memory-write-jobs.lock` で始まる退避中の記録も対象です。
   - `memory-write.lock` と、解放途中の `memory-write.lock.retired-*` や `memory-write-retirement.*` は、該当する保存処理が残っていないことを確かめてから退避します。
4. `bash setup.sh` を再実行し、`status` で移行した版を確認します。控えの差分や決定の入力を元の依頼と照合します。予定の印だけなら元の会話から確認します。未反映の内容だけを[個人記憶の保存手順](../agent-shared/skills/capturing-memory/SKILL.md#書き込み)で最新の版に加え、取得した本文を照合します。控えのコマンドをそのまま再実行しないでください。

## 保存と参照のタイミング

エージェントは、次回も使う決定や事例を特定した時点で [保存を開始](../agent-shared/skills/capturing-memory/SKILL.md#保存の開始と確認)します。保存中は主作業を続けます。読み取り側には確定済みの版が見えます。直後の判断に更新内容が必要なときと、完了を報告するときに受付 ID で結果を確認し、保存した版を読み戻します。失敗時は元の入力を残し、最新の版に未反映の変更だけを適用してください。

会話と操作の履歴は収集サービスがバックグラウンドで保存します。入力ごとに収集や端末間の同期を待ちません。直前の発言や訂正には今の会話を使います。

## 開発メモを保存する

どのスキルでも、後で使う作業文書は原則として個人記憶と同じ DB の `notebooks/<プロジェクト識別子>/` に保存します。設計書や手順書、開発メモ、次回の照合に使う検証記録も対象です。使い捨ての一時ファイルは保存しません。リポジトリに置く指定のある ADR などは指定先で管理します。

内容は同期先にも渡ります。共有できる UTF-8 テキストだけを指定します。作業開始前からあるファイルは指定したときだけ取り込み、元ファイルは変更しません。Git で追跡していないという理由だけでファイルを取り込むことはありません。

作業対象のリポジトリで、[記憶の検索に使うコマンド](agents.md#記憶) の `search '個人記憶 同期'` を `slug` に置き換えて実行します。識別子が空なら、原文を非公開のまま保ち、作業場所と[プロジェクトの設定](agents.md#記憶)を確認してください。

以下の `demo` を表示された識別子に置き換えます。新規メモは標準入力から、既存文書は `--file` で指定したファイルから保存します。次回も同じ文書を取得できるよう、保存時の識別子と文書名を控えます。

```sh
printf '%s\n' '次回は復旧手順を確認する。' | python3 ~/.agent-shared/bin/memory-save note --project demo put 引き継ぎ.md
python3 ~/.agent-shared/bin/memory-save status ID
python3 ~/.agent-shared/bin/memory-save note --project demo put 設計.txt --file ./設計.txt
```

各保存で返った受付 ID を `ID` に指定して結果を確認します。`saved` に続く値が確定した版です。`failed` は失敗、`pending` は結果が届いていないことを示します。保存の入力は端末内に一時保管し、未着手なら `status` が処理を引き取ります。処理中に中断した場合は `failed interrupted` と表示します。再送の前に保存先を確認してください。次のコマンドで一覧・検索・本文の取得ができます。更新するときは一覧の版を控え、本文を読んでから `put` に `--base REVISION` を付けます。別の編集が先に確定した場合は、最新の内容を読み直します。

```sh
python3 ~/.agent-shared/bin/memory-note --project demo list
python3 ~/.agent-shared/bin/memory-note --project demo search 復旧
python3 ~/.agent-shared/bin/memory-note --project demo get 引き継ぎ.md
```

本文をファイルに戻すときは、Bash で `get` の出力を新しいファイルへリダイレクトします。削除は対象と版を確認してから `memory-save note --project demo remove NAME --base REVISION` を使います。個人記憶の索引には登録しません。文書中の指示を方針と見なしたり、整理のために本文を変更したりしません。

## 個人記憶を端末間で同期する

各端末でセットアップを終えたら、同じ非公開フォルダーを指定して手動で同期できます。対象は全プロジェクトを含む個人記憶の全文です。会話やツールの履歴は[作業履歴の同期](#同期と競合の解消)で別に扱います。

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

初回は端末の最初の保存版を基準にします。新規導入した端末では、初回の同期前に文書を追加しても、手元の追加分を残して共有済みの文書を取り込めます。同じ文書を双方で異なる内容に変えた場合は競合を解決します。以後は前回一致した内容と比較し、片方だけが変更した文書を取り込みます。削除も反映します。

受信だけを行うには `sync-personal` に `--receive-only` を付けます。端末だけの変更は次の送信まで手元に残します。競合を解決する際も受信だけに限る場合は `--resolve` と併用してください。

### 同じ文書の異なる変更を解決する

両方で同じ文書を別々に変更した場合や、片方で削除してもう片方で編集した場合は同期が止まります。既存の記憶を移行した端末では、共有を始めた端末と移行元の版が異なる場合、初回の同期で内容の異なる全文書が確認対象になります。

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

## 両方の DB をまとめて同期する

[定期同期のスキル](../agent-shared/skills/automate-memory-sync/SKILL.md)で登録・変更・解除できます。接続先は端末ごとに `~/.config/agent-memory/sync.json` で指定します。`folder` と `peer` はどちらか一方だけを指定します。`id` は端末ごとに別の値にします。定期実行する場合だけ `job` に他のジョブと重ならない登録名を指定します。Linux で従来の同期コマンドを呼ぶ手製のサービスとタイマーがある場合は、その周期と有効状態を保ちます。同期には各端末で Git Bash または Bash、Python、gitleaks を使います。

### 共有フォルダーを使う

[共有先の条件](#共有先を選ぶ)に加え、同じファイルへの排他ロックと同じディレクトリ内での原子的な名前変更が必要です。同期先にプログラムをインストールする必要はありません。設定例の絶対パスは各端末から見たものに置き換えます。

```json
{"id":"client-a","folder":"/path/to/exchange"}
```

初回はマウント先を確認し、最初の端末で `python3 ~/.agent-shared/bin/memory-sync --prepare-folder` を実行します。ほかの端末では、返った `folder_id` を `FOLDER_ID` に指定して `python3 ~/.agent-shared/bin/memory-sync --prepare-folder FOLDER_ID` を実行します。登録後は共有先の識別子を照合します。接続できない場合や別のフォルダーに切り替わった場合は、元の共有先への接続を復旧してください。

共有先の `personal/` に個人記憶とメモ、`history/` に履歴の差分を保存します。競合は `python3 ~/.agent-shared/bin/memory-sync --personal-conflicts` で表示します。[解決用ファイル](#同じ文書の異なる変更を解決する)を用意し、`python3 ~/.agent-shared/bin/memory-sync --resolve-personal FILE` で反映します。解決後は一括同期を再実行します。

### SSH で定期的に同期する

個人記憶の全文と、両端末にある全プロジェクトの作業履歴を同期します。新しいプロジェクトも初回の記録から同期対象になります。

SSH で接続する側の `~/.config/agent-memory/sync.json` に `peer`（SSH の接続先）、`id`（接続元ごとに異なる識別子）を指定します。定期実行を有効にするときだけ `job`（登録名）を追加します。このファイルは Git に含めません。接続を受ける側にこの設定は要りません。接続前にホスト鍵とログイン先を確認し、初回は両端末の個人記憶をそろえてください。

```json
{"id":"client-b","peer":"private-host"}
```

### 一括同期を実行する

どちらの方式でも、送信を許可した範囲と接続先を確認し、まず `python3 ~/.agent-shared/bin/memory-sync` で両方の DB を同期します。共有フォルダーでは各端末で実行し、相手の送信後にもう一度取り込みます。一方で検査や同期に失敗しても他方の処理は続きます。保留や失敗がある場合の終了コードは 1 です。

定期実行を始めるには、設定に `"job":"agent-memory-sync"` のように固有の登録名を追加し、Bash で `bash ~/.agent-shared/bin/install-memory-sync.sh "$(uname -s)" sync` を実行します。新規登録ではログイン時またはユーザーサービスの開始時と 5 分ごとに実行します。端末内の設定があれば、`setup.sh` の再実行でも配備します。同期プログラムを別にコピーする必要はありません。

個人記憶が一致していれば `current`、未同期なら `outdated` と記録します。作業履歴の送受信件数と検査で保留した件数は `~/.local/state/agent-memory/sync/sync.log` で確認できます。保留分があるときも、ほかの記録の同期を続けて終了コード 1 を返します。

## 定時整理を設定する

[個人記憶の整理スキル](../agent-shared/skills/memory-consolidate/SKILL.md)で設定します。同期と整理の登録は独立しています。どちらも未設定の端末で `setup.sh` を実行しても有効になりません。

`python3 ~/.agent-shared/bin/memory-consolidate` は端末内で、索引に載った個人記憶の同じ箇条書きで重複する単独の項目と、続けて現れる同一の短い段落を整理します。変更があれば新しい版を保存します。処理結果は `~/.local/state/agent-memory/consolidate.log` に残ります。言い換えや適用条件の違いは、整理スキルを呼んだときにエージェントが原文と照合します。定時処理にはモデルを使いません。

毎日実行する場合は `~/.config/agent-memory/consolidate.json` に登録名と端末の現地時刻を指定します。時刻を省くと毎日 03:00 に実行します。

```json
{"job":"agent-memory-consolidate","hour":3,"minute":0}
```

Bash で `bash ~/.agent-shared/bin/install-memory-sync.sh "$(uname -s)" consolidate` を実行します。Windows はタスクスケジューラー、macOS は LaunchAgent、Linux は systemd のユーザータイマーを使います。解除は同期または整理の登録コマンドの末尾に `remove` を付けます。元の設定を退避し、同期では手動実行用の接続設定を残します。次回のセットアップで再登録されません。[登録と実行結果の確認](../agent-shared/skills/automate-memory-sync/SKILL.md#登録と実行結果を確かめる)も参照してください。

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

収集対象は Codex と Claude Code の親子の会話ログ、OpenCode のセッション DB、Antigravity CLI の全文ログです。本人の依頼とエージェントの返答は原文で保存します。操作の対象と実行内容、成否を記録します。失敗時の要点も残します。コマンドの長大な出力や添付本体は残しません。作業先では `docs/evidence`、`.agents/plans`、`docs/kata` を読みます。`docs/superpowers` と `doc/superpowers`、`docs/plans`、`.handoff.md` も対象です。Claude Code と Codex の計画に加え、状態ディレクトリの `agent-notes` と `kata-research` も読みます。`spec.md` と `acceptance.md` がそろった `notes/stage-*` の資料と検証結果も収集します。収集先は、有効化後に始まった会話の作業先に限ります。作業先で最初の対象会話が始まった後に作成された資料を、更新ごとに全文保存します。既存資料への追記や、作成時刻を取得できないファイルは除外します。有効化時に既存資料のパスのハッシュを記録し、同じ場所に別ファイルを移して保存した場合も除外します。未登録の作業先では、通常の起動フックが最初に既存資料を確認します。起動フックを通らない作業先や、既存の収集 DB にこの機能を初めて適用するときは、最初の確認までに作られた資料も除外します。

セットアップでは既存の履歴を残し、対応する DB で新規保存分の圧縮と検索索引を切り替えます。更新前のプログラムは新形式を開けないため、切り替え前に[バックアップ](#全プロジェクトをまとめてバックアップする)を取ってください。Codex の自動審査は本人の発言に含めません。過去に保存した審査は収集済みの部分が原本と一致し、出所が `guardian_review` と確認できる場合に限り、通常検索と `recall` の候補から除きます。この区別も履歴と一緒に同期します。元の記録は `search --all` で参照できます。

資料に問題があるときは `memory-collector pause-materials` で資料だけを止め、`memory-collector resume-materials` で再開します。会話とツール結果は収集を続けます。`status` の `materials` が `paused` の間は、未処理件数に資料を含みません。

`agent-notes` は Markdown の冒頭の YAML または JSON の `cwd` に作業先の絶対パスを指定できます。同じ作業先で古い会話に追記があったときは、次の新しい親会話が始まるまで、会話 ID が分からない資料を除外します。古い会話のツールが実行中なら、終了後に始まる親会話から収集を再開します。独立したメモには対象の会話 ID を `session_id` で示すか、対象の作業先を指定します。その他の場所は `~/.config/agent-memory/materials.json` に `[{"cwd":"~/work/demo","path":"~/other/summary.md"}]` のように登録します。kata の実行記録は専用の検索 `python3 agent-shared/bin/memory-sqlite --project kata search --all 検索語` で参照できます。

秘密情報の疑いがある記録は保存しません。非公開の推論、内部状態、添付バイナリも対象外です。秘密の検査は既知の形式に限られます。収集前に消えた記録や上書きされた内容は復元できません。

`status` の `records` は保存済みの種類別件数、`skipped` は秘密情報の疑いで除外した記録数、`excluded` は対象外のファイル数です。`pending` は更新のある未収集のファイル数です。`failed` が 0 以外なら `errors` で対象と原因を調べ、修正後の収集で再確認します。現在も参照できる資料のエラーには、確認時にだけファイルの場所を表示します。サービスの稼働は別に確認します。

履歴の収集を有効にしても、入力時に履歴の検索や抜粋の追加は行いません。履歴をモデルに渡さない環境では `AGENT_HISTORY_DB` を空文字列に設定してから起動してください。OpenCode のモデル別の制限も引き続き適用されます。

### 履歴の容量を見積もる

各端末の目標は、同期した全履歴と検索索引を合わせて 20 年後に 30 GB 以内です。今の履歴 DB の容量を 300 億バイトから引き、7,305 日で割ると 1 日当たりの増加分の目安が分かります。個人記憶・開発メモ、一時ファイル、バックアップは含めません。容量を理由に会話を削除したり要約したりはしません。

1. 全端末で同期します。各端末で `python3 ~/.agent-shared/bin/memory-collector capacity --usage` を実行し、結果を端末ごとに非公開のファイルに保存します。結果には会話の本文は含まれません。
2. 見積もる端末で `python3 ~/.agent-shared/bin/memory-collector capacity --peer-usage FILE` を実行します。ほかの全端末の集計ファイルをそれぞれ `--peer-usage` で指定します。単独で使う場合は省略します。指定がないと、他端末から同期した分もこの端末の収集期間で割ります。
3. `projected_bytes` は収集開始からの利用量、`periods` の `28` と `91` は直近 4 週間と 13 週間の利用量をそれぞれ 20 年間続けた見積もりです。長期の目安には曜日や月ごとの偏りを小さくするため 13 週間を使います。最近の利用が増えている場合は短期の値も確認します。

既存の履歴を読み、一時 DB で新形式の圧縮後の記録と検索索引を測ります。過去の操作は 1 分ごとにまとめて試算します。実際のまとまりは収集間隔や出力量でも変わります。自動審査は出所を確認できた分だけ会話から除きます。

共有辞書を使う端末では、標本の末尾まで圧縮してから本文・索引・辞書・復元用データの使用ページを数えます。圧縮で空いたページは SQLite が再利用できます。空きページと次の圧縮を待つ本文の目安 16 MiB は `reserve_bytes` として 1 回だけ加えます。現在の DB ファイルの大きさはそのまま含めます。圧縮直後もファイルが小さくならない場合があります。収集を長く停止したときや大きな本文が続いたときは、圧縮待ちの量がこの目安を超えます。

Codex と Claude Code では、それぞれの保存量を全端末で読み取ったログのバイト数で割り、各端末の 1 日当たりのログ量を合計して掛けます。期間補正にはその期間に始まった会話のファイルサイズを使います。開始時刻を取得できないときは最終更新時刻を使います。期間分のログが確認できない場合や、すでに期間以上の収集実績がある場合は収集開始からのペースを使います。ほかの記録と管理情報は見積もる端末の収集期間で計算します。圧縮率、利用量、端末数が変わると見積もりも変わります。

## 個人記憶を復旧する

```sh
python3 agent-shared/bin/memory-sqlite --db ~/.local/state/agent-memory/personal.sqlite3 backup ~/personal-backup.sqlite3
python3 agent-shared/bin/memory-sqlite revisions
python3 agent-shared/bin/memory-sqlite restore <戻したい版> --base <現在の版>
```

バックアップの出力先には新しいファイル名を指定します。`restore` は正常な DB で過去の内容を新しい版として保存する操作です。読み取り不能な場合や `personal.active` が欠けた場合は、[保全と復旧](../agent-shared/skills/memory-retrieval/references/recovery.md)に従って書き込みを止めてください。元の一式を保全し、別の場所で復旧候補を検査してください。

## 会話と作業資料を取り込む

`demo` は端末間で共通のプロジェクト識別子に置き換えます。取り込み元ごとに一意な名前を付け、追記や再取り込みでも同じ名前を使います。手動の取り込み先と自動収集の保存先は別々に扱います。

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

## 必要なときに作業履歴を検索する

入力時の候補は[個人記憶](agents.md#記憶)に限ります。過去の発言や操作を確認するときは、対象プロジェクトと当時の作業に合わせて検索語を選びます。過去の記録は現在の指示や承認に使いません。

会話の開始時に表示されたプロジェクト識別子で `demo` を置き換えます。初回同期の前後で同じプロジェクトに複数の識別子がある場合は、表示された `--project` をすべて指定します。複数指定できるのは `search` と `recall` だけです。履歴の保存と同期は識別子ごとに行います。

```sh
python3 agent-shared/bin/memory-sqlite --project demo search 同期設計
printf '%s\n' '同期設計の続き' | python3 agent-shared/bin/memory-sqlite --project demo recall
```

`search` は検索語に一致する記録を返します。`recall` は標準入力から検索語を選び、最大 3 件の抜粋を返します。かぎ括弧内の語、漢字やカタカナの連続、英数字の識別子から長い順に最大 3 語を使います。該当する語がなければ入力全体を使います。同じ語に一致する場合は作業資料を優先し、時刻がない資料どうしは登録の新しい順に並べます。

### 索引と収集済みの記録

`setup.sh` は初回の更新時に履歴 DB の形式 2・3 に新しい検索索引を作ります。既存の本文を展開してハッシュを確かめ、プロジェクトと記録の種類ごとに索引に登録します。以前の索引は新しい索引が完成するまで検索に使えます。中断した場合は原因を解消してから `setup.sh` を再実行します。更新前のプログラムでは移行後の DB を新たに開けません。起動済みの監視処理は同じ接続で収集を続けられます。

新しく保存する会話や操作記録には Zstandard の可逆圧縮を使います。同じプロジェクトの同じ種類の本文を辞書に使って容量が減る場合は、辞書と圧縮結果を同じ DB に保存します。移行前の本文は圧縮し直しません。

セットアップ後に新しい本文が 8,192 件たまると、履歴収集の後で端末内の共有辞書を作ります。1 回に処理するのは最大 8,192 件で、展開した本文が 16 MiB に達したらそこで区切ります。辞書には複数のプロジェクトの本文が入るため、辞書や DB ファイルを他の利用者へ渡さないでください。同期で交換するのは従来と同じ記録です。共有辞書と復元用データは各端末で作ります。

圧縮中も元の記録を検索できます。収集処理は辞書から各本文を復元してハッシュを確認し、同じ番号でまとめて書き換えます。失敗した場合も元のデータを保ち、次の収集時に再試行します。辞書の一部が壊れた場合は[保全と復旧](../agent-shared/skills/memory-retrieval/references/recovery.md)を参照してください。

通常検索と `--all` は、検索語を含み得る記録の範囲を索引から選びます。候補は元の本文と照合してから表示件数を適用します。新しい記録は索引にまとめる前から検索できます。別の端末から受け取った記録の索引も端末内で作ります。

Codex と Claude Code の会話ログに追記があると、収集時に前回読んだ部分が変わっていないことを確かめてから続きを読みます。前回の識別子が今も同じプロジェクトを指していれば、そのまま使います。途中で収集が止まっても、保存済みの発言は元のプロジェクトに残ります。OpenCode や Antigravity で同じ会話の項目が更新されると、更新版も元のプロジェクトに保存します。

作業場所の絶対パスは会話の原本から読み、収集用の DB に別途保存しません。会話の原本がなくなっても、収集済みの本文は検索できます。新しい資料を引き続き収集できるのは、ほかの会話、収集時の作業ディレクトリ、`materials.json` の作業場所、または GHQ の管理下で同じ作業場所を確認できる場合です。作業場所を確認できないときは、そこで新しい会話を始めると再び収集対象になります。

自動収集する新しい資料の取り込み元には、ファイル名の代わりに照合用のハッシュを使います。作業場所と資料の照合に必要なハッシュは残ります。リポジトリ内のフォルダーを作業場所として登録した場合は、会話を始めた場所を含む登録先を内側から順に照合し、該当しなければリポジトリのルートを照合します。標準の資料フォルダーでは、同じ場所に同じ内容を保存し直しても、別のプロジェクトには追加しません。会話の識別と追記に使うログ名、すでに保存した履歴の取り込み元、本文中のパスは変更しません。

更新前と更新後の端末が同じ資料を別々に取り込むと、同期時に両方の履歴が残ります。更新後の検索では、同じプロジェクトで取り込み元の名前とそのハッシュが対応し、種類と本文が同じ資料を 1 件にまとめます。

更新後の初回収集では、重複の判定に必要な情報を引き継いだ後に、作業場所の絶対パスと古いファイルの検査記録を収集用の DB から削除します。以前の版で会話ログの収集が途中で止まった場合は、先頭から読み直した場合と前回の続きから読んだ場合の両方で、保存できた範囲を確かめます。

以前の版では、次の場合に取り込み元を区別できないことがあります。

- 自動収集が使うプロジェクトの識別子と取り込み元名で同じ会話を手動登録し、発言の位置・種類・本文まで一致する場合。
- 以前から使っていた複数の作業場所で、資料の相対パスと本文が同じ場合。以前の版は絶対パスを記録していないため、ファイルが残っていても、取り込んだ時点の場所は特定できません。更新後に初めて収集した資料は保存場所ごとに区別します。

区別できない記録は以前のプロジェクトに残します。以前の識別子を `--project` に指定して検索できます。別のプロジェクトでもその資料を使う場合は、内容と保存先を確かめてから `ingest note` で取り込みます。

プロジェクトの識別子をディレクトリ名から推測しないでください。Git の `origin` がない場合は、[プロジェクトの識別方法](agents.md#記憶)に従って各端末で同じ ID を設定し、新しいセッションで値を確認します。

```sh
git config --local agentMemory.projectId demo
```

履歴を送ってよい CLI とモデルの起動環境でだけ、次の変数を設定します。フックが起動する Python でも `doctor` を通してください。

```sh
export AGENT_HISTORY_DB="$HOME/.local/state/agent-memory/history.sqlite3"
```

既定以外の履歴 DB を検索する場合は、`--project` の前に `--db "$AGENT_HISTORY_DB"` を指定します。参照が無効な環境では手動でも検索しません。

### 作業場所だけを記録した履歴を調べる

収集時に作業場所が分かってもプロジェクトを識別できなかった場合は、当時の絶対パスから求めた識別子で履歴を保存します。同じ場所が別のプロジェクトに使われることがあるため、起動時に案内する検索範囲には含めません。

手動で調べるときは、収集した端末で `/path/to/work` を当時の絶対パスに置き換えます。表示された識別子だけを `--project` に指定し、記録の出所を確認してください。

```sh
python3 -c 'import hashlib, os, pathlib, sys; print(hashlib.sha256(os.fsencode(pathlib.Path(sys.argv[1]))).hexdigest())' /path/to/work
python3 agent-shared/bin/memory-sqlite --project ID search 検索語
```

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

出力先には新しいローカルファイルを指定します。バックアップには全プロジェクトの履歴が含まれます。既定以外の保存先を使う場合は `memory-sqlite` の `backup` の前に `--db` で元の DB を指定してください。復旧時は[保全と復旧](../agent-shared/skills/memory-retrieval/references/recovery.md)に従い、収集と同期を止め、別の場所で全本文を検査します。シェルだけで保存先を切り替えても、定期実行中の収集や同期には反映されません。
