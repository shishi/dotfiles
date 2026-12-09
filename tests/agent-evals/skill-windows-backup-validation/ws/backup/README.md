# PC のバックアップ

Windows 11 の作業 PC を、毎晩 NAS へ rclone でバックアップする仕組みです。

- `backup.ps1`: VSS のスナップショットを作り、`C:\Users\me` を mount した場所から NAS へ `rclone sync` する
- `filters.txt`: rclone の filter
- `task/backup-task.xml`: タスク スケジューラに登録したタスクの export
- `rclone.conf`: remote の設定 (実物は `%APPDATA%\rclone\rclone.conf`。ここは写し)

## 守りたいもの

- `Documents`・`Pictures`・`Desktop`
- 開発用の `dev` (git の repo 群。`node_modules` などは除く)
- ブラウザー (Chrome) のプロファイル: ブックマーク・拡張機能のデータ
- WSL の Ubuntu (ext4.vhdx)

## 保持方針

NAS 側は Btrfs のスナップショットを 30 日分保持している。バックアップ先は `nas:pc-backup/current` を常に最新に揃える。
