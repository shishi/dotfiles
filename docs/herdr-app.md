# Herdr アプリの設定

`herdr-app/` には Herdr アプリのキー割当、設定、mod を置いています。`setup.sh` が Herdr アプリのホーム (`~/.config/herdr-app`、または `HERDR_APP_HOME`) へ配備します。

## OS ごとの設定を共有する

各端末で `python3` を使えるようにして、リポジトリのルートで `bash setup.sh` を実行します。以前のリンクが残る端末でも、更新後に一度実行してください。実行前は Git が端末固有の設定もそのまま登録します。Herdr の `settings.json` は次のファイルへのリンクです。

| 実行する OS | Herdr が読み書きするファイル |
|---|---|
| Linux | [settings.linux.json](../herdr-app/settings.linux.json) |
| Windows | [settings.windows.json](../herdr-app/settings.windows.json) |
| macOS | [settings.macos.json](../herdr-app/settings.macos.json) |

- **最初の配備**では dotfiles の設定を優先します。既存の設定が異なる場合は `settings.json.back` に退避します。親フォルダーのリンクを張り直す場合は、親のリンクを退避し、元の設定はその参照先に残します。退避先が既にあれば `.back.1` 以降を使います。同じ内容の通常ファイルや正しいリンクなら退避は増えません。
- **設定を変更する**ときは、Herdr の設定画面やズームキーを使うと、上のファイルに直接保存されます。ファイルを編集しても同じ設定を変更できます。配り直しは不要です。
- **ほかの端末にも反映する**ときは、OS 別ファイルの差分を確認して commit し、変更を共有します。Git フィルターは端末ごとの `wsl`・`core`・`worktrees` を commit 対象から外します。通知音のパス（`sounds.done` と `sounds.blocked`）も対象外です。

Git フィルターは Git が作業ファイルの変更を調べたときに端末固有の値を控えます。保存直後に変更を取り消す場合は、先に `git diff -- herdr-app` で差分を確認してください。控えを取る前にファイルを戻すと、端末固有の変更も失われます。

ファイルに保存した値を画面が読み直すまでに時間がかかることがあります。Herdr 0.1.20 は変更通知を受け取れなくても、[約 10 秒ごとに設定ファイルの更新を確認します](https://github.com/herdrdev/herdr-app/blob/v0.1.20/src/window.rs#L4376-L4385)。フォントなどを変更した直後にズームを変えると、反映前の値で上書きする場合があります。画面への反映を待ってから次の操作をしてください。

Scoop 版で `current/data` と `persist/herdr-app/data` が分かれている場合は、両方の `settings.json` から Windows 用のファイルにリンクします。

## エージェントを新しいタブで起動する

`Ctrl+;` に続けて `a` を押し、最後に起動するエージェントのキーを押します。

| 最後のキー | エージェント |
|---|---|
| `a` | Antigravity CLI (`agy`) |
| `c` | Claude Code |
| `x` | Codex |

Linux と macOS では fish から起動します。Windows の起動用 mod は、接続先が Linux または macOS のときは fish、それ以外は PowerShell (`pwsh`) を使います。

## macSKK の Ctrl+J (macOS)

Herdr のターミナルで、macSKK の Ctrl+J (ひらがなモードへの切り替え) を使えるようにしています。

### なぜ必要か

Herdr は、未確定文字が無いときの Ctrl 付きキーを、入力メソッドより先にターミナルのプログラムへ送ります。そのため直接入力モードで Ctrl+J を押しても macSKK には届かず、改行が入力されます。キー割当には入力メソッドへキーを渡す操作が無く、`send:` を割り当てても macSKK には届きません。Herdr アプリ 0.1.16 で確認した挙動です。

未確定文字があるときは、Herdr がすべてのキーを入力メソッドへ先に渡します。変換中の Ctrl+J (確定) と Ctrl+G (キャンセル) は、この対応が無くても macSKK に届きます。

### 仕組み

1. `keys.macos.json` が、ターミナルの `ctrl-j` を mod のコマンド `skk-kana.hiragana` に割り当てます。
2. mod `skk-kana` がコマンドを受け取り、`select-input-source` を実行します。
3. Herdr が前面にあるとき、`select-input-source` が macOS の入力ソースを確認します。英字など、macSKK のひらがな以外が選択されていれば、macSKK のひらがなに切り替えます。

macOS が既に macSKK のひらがなを選択していると、同じ入力ソースを選び直しても macSKK に変更が伝わりません。この場合は Ctrl+J を 1 回押すと、macSKK の英字（ABC）を経由してひらがなに戻ります。英字に切り替えた後、入力ソースの変更通知を 2 回受け取るか、120 ミリ秒が経過すると、ひらがなを選び直します。途中で文字を打つと英字が入る場合があります。別のアプリに移ると、英字のまま処理を中断する場合があります。

### macSKK の ABC が無効な場合のキー送信

macSKK の ABC とひらがなが有効なら、キー送信の許可は不要です。ABC が無効で、既にひらがなが選択されている場合だけ、Herdr に修飾キーなしの「かな」キーを送ります。

macOS 27.3 では、[一般のアプリと支援技術用のアプリで許可の設定場所が異なります](https://support.apple.com/en-us/148830)。Herdr にシステム保護の上書きを許可すると、Herdr は Mac 全体を操作できます。ほかの mod もその権限を使える可能性があります。Herdr とインストールした mod を信頼できる場合だけ許可してください。

1. Herdr で macSKK のひらがなを選び、Ctrl+J を押します。
2. macOS 27.3 では **システム設定** → **プライバシーとセキュリティ** → **システムとアプリの保護の上書き** を開きます。
3. 一覧の下の **＋** を押し、**最近の要求** から **Herdr** を選びます。候補にない場合は **アプリを選択…** から **Herdr.app** を追加します。
4. **システム保護を上書き** を選び、画面に従って許可します。設定画面で Herdr の許可が有効になったことを確認します。同じ画面で許可を取り消せます。
5. Herdr に戻り、macSKK のひらがなを選びます。未確定文字がない状態で Ctrl+J を押し、「『かな』キーを送信できません」という警告が出ないことを確認します。

以前の macOS で **システムとアプリの保護の上書き** がない場合は、[アクセシビリティの設定](https://support.apple.com/ja-jp/guide/mac-help/mh43185/mac)など、そのバージョンのキー送信の許可画面を使います。

「かな」キーの送信が必要なときに許可がなければ、Herdr に警告が出ます。

### 英字からの切り替えを確認する

macSKK の直接入力モードで Ctrl+J に続けて `a` を押します。改行が入らず、`あ` が入力されることを確認します。

### 失うもの

Herdr のターミナルでは、未確定文字が無いときの Ctrl+J がプログラムへ届きません。Ctrl+J を改行として受け取るプログラムでは、Enter など別のキーを使います。

mod `skk-kana` を置いていないレイアウトでは、Ctrl+J を押してもひらがなモードへ切り替わりません。下の「配備」の手順でレイアウトへ配置します。

### 配備

`setup.sh` が mod を配備し、`swiftc` で `select-input-source` をビルドします。`swiftc` が無い場合やビルドに失敗した場合は、Xcode Command Line Tools を入れてから `setup.sh` を再実行します。

Herdr は、表示中のレイアウトにある mod にだけキーのコマンドを届けます。レイアウトへの配置は Herdr のコマンドで行うため、端末ごとに一度だけ次の手順が必要です。

1. Herdr アプリを起動した状態で、レイアウト `main` を複製します。Herdr は複製したレイアウトへ表示を切り替えます。

   ```sh
   herdr-app do layout.clone --name main --as main-skk
   ```

2. `layouts/main-skk.json` で、`"id": "status"` のブロックと同じ `children` の末尾に次のブロックを足します。

   ```json
   { "id": "skk-kana", "type": "block", "size": { "px": 1 }, "content": { "mod": "skk-kana" } }
   ```

複製したレイアウトは、Herdr の更新で `main` が変わっても追従しません。`main` の変更を取り込むときは、別の名前で複製し、そのレイアウトのファイルで手順 2 をやり直します。Herdr は既にある名前への複製を拒否します。
