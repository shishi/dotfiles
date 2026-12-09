---
name: windows-backup-validation
description: Windows の VSS・rclone バックアップで、実スナップショット・除外・リンク先・スケジュール実行・復元を検証する場合に使います。
---

# Windows バックアップから復元できるか確かめる

対象 repo の README・filter・実行スクリプト・関連記憶から保存対象と復元条件を取得します。バックアップが読み込む設定ファイルと remote の接続先を確認します。`rclone.conf` の難読化パスワードも認証情報として本文・ログに出しません。個人の remote 名や保存先を手順に固定しません。

1. **転送対象を照合する。** 実パスに filter を順に適用し、意図した集合と比べます。広い部分一致で lockfile、LevelDB の log、利用者の文書を落としていないか確認します。rclone は既定で symlink と junction を飛ばします。リンク本体・参照先のどちらを保護するか決め、別ジョブを含め欠落・二重化を調べてから追従の要否を決めます。
2. **本番の宛先を保護する。** `sync` は宛先の余剰データを削除します。元の保持方針に従い、検証には隔離先か既存の DryRun を使います。本番に向いた登録済みのタスクや実行スクリプトを、DryRun を付けずにそのまま手動で実行するのも、本番への `sync` です。I/O エラー時も削除する `--ignore-errors` を列挙失敗の対処に加えません。
3. **実行条件を再現する。** 実 VSS とスケジュール実行の確認は、スクリプトとタスクの複製で行います。複製では転送先・mount 先・ログ・タスクが起動するスクリプトを確認専用にし、入力は本番と同じにします。複製に定期トリガーが無いことと、確認の間に元のタスクの実行時刻が来ないことを確かめます。実 VSS は必要な権限で snapshot を作り、mount 先の入力を列挙します。スタブや VSS 無効の DryRun は別に記録します。スケジュール実行は、複製したタスクに登録済みのタスクと同じ account・logon type を設定して、NAS の列挙と読み書きを確かめます。S4U はネットワーク・暗号化ファイルへアクセスできないため、認証方式を運用方針と照合します。
4. **転送後に復元する。** 終了値と列挙漏れ、skip/NOTICE、転送結果を確認します。バックアップ先から隔離先に復元し、ファイル内容・アプリデータ・権限・起動を確かめます。WSL やデータベースは採用した snapshot/export と対応する復元入口を使います。今回の snapshot と mount だけを片付けて解放を確認します。

[rclone sync](https://rclone.org/commands/rclone_sync/)・[filter](https://rclone.org/filtering/)・[local backend のリンク](https://rclone.org/local/#symlinks-junction-points)・[Task Scheduler の logon type](https://learn.microsoft.com/en-us/windows/win32/api/taskschd/ne-taskschd-task_logon_type) を使用版と照合します。
