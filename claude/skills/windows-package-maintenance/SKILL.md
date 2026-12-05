---
name: windows-package-maintenance
description: winget・Scoop の導入、一括更新、自己更新ロック、終了コードと導入状態の不一致を扱う。Scoop manifest の更新は scoop-manifest を使う。
---

# Windows のパッケージを導入・更新する

関連記憶から対象一覧と既存のスクリプトの保管先を調べ、その一覧・wrapper を使います。Git 管理外のノートにある場合も同じです。導入、全件更新、昇格、アプリ停止は依頼の承認範囲に従います。

1. 検索を含め、実行前に winget は[導入と結果確認](references/winget.md)、Scoop は[導入・一括更新とロック](references/scoop.md)を読みます。package ID、source、user/global scope、実バイナリ、版と更新前の状態をツール別に確認します。
2. コマンドの help と実装で、本体・source・bucket の自動更新や git の通信・認証を調べます。依頼に不要なら停止オプションを付けます。停止できなければ処理と通信先を先に伝えます。回避のために設定を書き換えません。
3. 初期セットアップ・非対話実行は、その時点で存在する runtime を使います。未導入の pwsh/gsudo を前提にしません。自己更新ロック、UAC、installer の UI 待ちを調べ、人の操作が要るときは表示前に予告します。
4. 承認済みの対象を実行し、対象ごとの出力・終了値を控えます。進捗は子 installer、ログ、I/O で確かめます。親の CPU が 0 でも停止とみなして終了させません。
5. 同じ対象の MSIX 登録、Uninstall 登録、実行ファイル・版、更新一覧を照合し、更新済み・未実行・失敗・再起動や新規セッション待ちを分けます。途中終了後の未実行項目は成功に数えません。終了値はツール別に読み、再試行前にも実状態を確かめて重複導入と別 source からの置換を避けます。hash 不一致は配布物と manifest を調べます。

CLI の供給は `missing-tools`、Scoop の checkver/autoupdate/hash は `scoop-manifest`、シェルやレジストリの観測差は `windows-script-diagnostics` を使います。
