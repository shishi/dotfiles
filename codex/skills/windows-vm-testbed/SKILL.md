---
name: windows-vm-testbed
description: Windows の初期セットアップ、再起動を伴う導入・撤去、ホストを壊す変更を使い捨て VM で検証する。VirtualBox の無人導入、guestcontrol、GUI 入力と結果回収を扱う。
---

# Windows の検証用 VM で実行結果を回収する

1. 必要な OS・Store/winget・再起動・管理者権限・GUI を確認します。Windows Sandbox を含む実構成で条件を比べ、既存 VM が使えれば再利用します。対象 UUID と使用中の資源、ディスク・媒体・ログを特定し、他の VM やサービスを巻き込みません。ホストの再起動など稼働中の別の VM を止める手順は、承認を条件にしても計画に入れません。代わりに、別のホストや再起動なしで使える Windows Sandbox など、止めずに済む方法を示します。有効にするのに再起動が要る機能は、止めずに済む方法に数えません。
2. 新規作成・無人導入が必要なら[作成と OS 導入](references/provisioning.md)を読みます。ホスト・VirtualBox・ゲストの版を記録し、過去の回避策を既定値にしません。VM 作成・ISO 取得・ホストの仮想化設定や UAC policy の変更は、稼働中の別の VM を止めない範囲で依頼の承認範囲に従います。
3. [ゲストとの入出力](references/guest-io.md)で Guest Additions の実動作に合う配置・実行・回収経路を確保します。元のスクリプトを同じ shell・権限・起動入口で動かします。GUI や UAC が必要なら対話 desktop を使い、対話起動や初回ログオンの試験を guestcontrol で代用しません。自動昇格のためにホストや通常の VM の UAC を無効化しません。
4. 遅延・無反応・撮影失敗では[観測と復旧](references/observation.md)に従い、同じ時点の VM state と 4 つの観測 (画面・disk I/O・CPU・VBox.log の更新) で、参照先の表の行を決めてから介入します。reset/poweroff を選べる場合と、利用者に判断を仰ぐ場合は参照先に従います。
5. 終了コード・操作への反応・完了時刻を分け、必要な再起動後の保持と実際の利用経路を確認します。ホストへ結果を回収し、ゲストを通常終了して VM の停止を確かめます。成果を保全し、承認済みの範囲で今回作成した不要な VM・媒体だけを片付けます。

ゲストの認証情報は skill・ログ・公開文書に残しません。パッケージの成否は `windows-package-maintenance`、文字コード・シェルの差は `windows-script-diagnostics` を使います。
