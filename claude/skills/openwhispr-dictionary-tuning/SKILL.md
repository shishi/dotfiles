---
name: openwhispr-dictionary-tuning
description: OpenWhispr の音声入力で繰り返す聞き間違いを、文字起こし履歴から見つけて辞書・整形の指示・置換に登録し、効果を確かめるときに使います。モデルの選定や OpenWhispr の導入そのものには使いません。
---

# OpenWhispr の聞き間違いを直す

Windows の OpenWhispr 1.11 系で LLM による整形を使う場合の手順です。履歴から候補を拾い、利用者が承認した組だけを登録します。別の版では、以下に示す 1.11.0 の実装を対象版の `resources/app.asar` で確認し直します。

コマンドはこの skill のディレクトリから Git Bash で実行します。Python 3 と組み込みの `WebSocket` がある Node.js 22 以降を使います。

## 1. アプリを操作できる状態にする

OpenWhispr を終了し、開発者用の接続口をループバックに限って開きます。次は winget の `OpenWhispr.OpenWhispr` を導入した場合です。

   ```bash
   powershell.exe -NoProfile -Command '$exe = Join-Path $env:LOCALAPPDATA "Programs\OpenWhispr\OpenWhispr.exe"; (Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"$exe`" --remote-debugging-port=9333 --remote-debugging-address=127.0.0.1" }).ReturnValue'
   ```

`0` は起動要求の成功を示します。WMI の `Win32_Process.Create` を使うと MSIX の外で起動します。MSIX 版 Claude Desktop の子として exe を直接起動すると、新規ファイルやレジストリ値がパッケージ専用の場所に入る場合があります。ファイルなら `%LOCALAPPDATA%\Packages\<パッケージ名>\LocalCache\Roaming\open-whispr` です。その場合、普段の設定・履歴・ログイン状態・自動起動登録と分かれます。

十数秒後、次のコマンドを実行して起動中のアプリに設定画面を開きます。最後に通常起動へ戻す際も同じコマンドを使います。

   ```bash
   powershell.exe -NoProfile -Command '$exe = Join-Path $env:LOCALAPPDATA "Programs\OpenWhispr\OpenWhispr.exe"; (Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = "`"$exe`"" }).ReturnValue'
   ```

`node scripts/ow-eval.mjs <file.js>` は設定画面でファイルを async 関数の本体として評価し、`return` で値を返します。`await ow.store()` で設定ストア、`await ow.reasoning()` で整形処理を取得できます。保存ファイルや `localStorage` を直接書き換えると画面と食い違うため、変更にはストアの setter を使います。

## 2. 候補と根拠を揃える

   ```bash
   python scripts/ow-history.py --since "2026-01-01 00:00:00" --json > history.json
   ```

`--since` は記録時刻を UTC の `YYYY-MM-DD HH:MM:SS` 形式の文字列として比べます。各行の `raw` は Whisper の生の文字、`text` は貼り付けた整形後の文字です。貼り付け先のアプリ名と利用者の修正後の文は履歴にありません。

利用者が直して送った会話や投稿を近い時刻の履歴と照合します。録音に確認済みの正解文があれば機械的に比べます。それ以外は前後の文脈から推測します。候補は「聞き間違い」「正しい表記」「根拠」「履歴 id」の表で示し、利用者の修正・確認済み正解文・推測を区別します。文脈から表記を決めきれないものは保留し、登録しません。候補がなければ調べた期間と件数を示します。

## 3. 登録前に同じ入力で測る

承認済みの組を `pairs.tsv` に「聞き間違い<TAB>正しい表記」で 1 行ずつ書きます。今の設定で結果を保存します。

```bash
python scripts/ow-history.py --since "2026-01-01 00:00:00" --raw-only > inputs.json
node scripts/ow-cleanup-check.mjs inputs.json pairs.tsv --save before.json
```

測定には前後とも同じスクリプト・入力・接続先・モデルを使います。本番の温度は `helpers/audioManager.js` の `cleanupTemperature` で 0 に固定され、設定画面からは変えられません。`processText` に温度を渡さない場合の既定値は 0.7 です。スクリプトは温度 0 と設定画面の思考抑制・推論量で整形を呼び、途中で切れた出力を失敗として扱います。

## 4. 候補に合う登録先を選ぶ

| 候補 | 辞書 | 整形の指示にある聞き間違いの表 |
|---|---|---|
| 英字の名前や専門用語がカタカナ等になる | 正しい綴りを登録 | 繰り返す聞き間違いを登録 |
| 専門用語が同音の別の語や存在しない語になる | 正しい語を登録してよい | 聞き間違いを登録 |
| 普通の語どうしで、どちらも文として成り立つ | 登録しない | 登録しない |

**辞書。** `updateCustomDictionary({add: [...], remove: [...]})` で変更し、`window.electronAPI.getDictionary()` で確認します。`window.electronAPI.applyDictionaryChanges` はデータベースだけを更新するため、再起動まで整形・Whisper のヒントには反映されません。修正の自動学習は貼り付け先を 30 秒間読み、空白区切りで比較します (`helpers/ipcHandlers.js` の `startMonitoring` と `utils/correctionLearner.js`)。日本語で長い文が辞書に入っていれば利用者の承認を得て消します。

**整形の指示。** [ひな形](references/cleanup-prompt.md)に組を加えて `setCustomPrompt("cleanup", 指示)` で保存し、整形が無効なら `setUseCleanupModel(true)` にします。ローカルモデル・自前サーバーなど既存の接続先とモデルを維持します。`toneStyleEnabled` は `setToneStyleEnabled(false)` で無効にします。有効時は貼り付け先の口調を優先する指示が加わり、句読点・用語以外の文字が変わります。

`config/languageRegistry.json` はカタカナの外来語を残す指示を追加します。直したい表記は表に明記します。日本語指定の Whisper が英字の名前をカタカナで返し、55 本の録音では辞書のヒントでも英字にならなかったため、英字への補正は整形で行います。名前でアシスタントを呼ぶ判定は整形前の文字を使うので、英字名とカタカナは一致しません。アシスタント用の操作ならこの判定を通りません (`config/agentDetection.ts`)。

**置換。** `setSnippets([...{trigger, replacement}])` は住所・メールアドレスなど単独で言う定型用です。置換は整形後に実行し、前後が文頭・文末・空白・記号のときだけ一致します。日本語の文中の語には当たりません (`utils/snippets.ts`、`hooks/useAudioRecording.js`)。`getDictionaryHintTiers` は辞書と置換の両方を Whisper のヒントと整形指示末尾の辞書一覧に加えます。見出しは UI の言語で変わります。誤表記を正しい綴りとして渡してしまうため、聞き間違いを置換に登録しません。

## 5. 登録後の結果と比べる

```bash
node scripts/ow-cleanup-check.mjs inputs.json pairs.tsv --save after.json
```

| 測定結果 | 判断 |
|---|---|
| 整形失敗・空出力が 1 件以上 | 本番と同様、スクリプトは生の文として数えます。この測定は比較に使わず、アプリで音声入力していないときに測り直します。 |
| 聞き間違いの残りが減った | 表の直しと句読点以外で変わった文が増えていなければ採用します。この件数は入力と出力の双方に表の直しを適用してから比べるため、残った聞き間違い自体は「残り」だけに数えます。件数が増えたら、辞書が表にないカタカナを英字に直したような正しい変更も含めて実際の文を確認します。 |
| 入力に表の組がない | 「残り」は比較できないため、それ以外で変わった文を見ます。関係ない語を改変した既存の組があれば、その文と原因の組を示します。組の削除・修正は提案し、利用者の判断を待ちます。 |

候補を拾った履歴は表の作成にも使ったため、実際より良い結果が出やすくなります。新しい履歴がたまったら、そこでも測ります。

## 6. 保存して元に戻す

1. 設定画面で `window.electronAPI.relaunchApp()` を呼び、正常終了時に設定を書き込みます。強制終了すると直前の変更を失う場合があります。再起動先は接続口を引き継ぎ、接続が切れた `ow-eval.mjs` は「接続が切れました」と表示して終了します。
2. 再起動後にプロセスがあって設定画面だけが開かなければ、接続口なしのコマンドで画面を開きます。プロセスがなければ、開発者用の接続口を付ける起動からやり直します。設定は正常終了時に保存済みです。再起動したアプリのストアと `getDictionary()`・`getSnippets()` で変更を読み返します。圧縮されることがある保存ファイルだけで判定しません。
3. OpenWhispr を終了し、接続口なしのコマンドで通常起動に戻します。`curl -s -m 2 http://127.0.0.1:9333/json/list` が接続できないことを確認します。
