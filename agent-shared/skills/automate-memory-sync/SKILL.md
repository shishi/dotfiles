---
name: automate-memory-sync
description: 個人記憶・開発メモと作業履歴の一括同期を定期実行するよう依頼されたときに使います。Windows・macOS・Linux での登録・状態確認・変更・停止・解除を扱います。手動同期や相談だけでは登録しません。
---

# 個人記憶と作業履歴を定期同期する

## 既存の同期を確かめる

1. [同期する相手と範囲](../memory-sync/SKILL.md#相手と対象を確かめる)を確認します。状態確認・停止・解除だけなら同期を起動しません。定時整理と履歴収集の設定や開始時刻は変更しません。
2. 実行ユーザーと登録名を確認し、設定と直近の実行結果を照合します。既存の登録を再利用し、更新する設定とジョブ定義は先に控えます。別のジョブを置き換えません。
3. [同期の設定](../../../docs/memory-sqlite.md#両方の-db-をまとめて同期する)に従います。接続情報は非公開の設定に置き、認証は既存の仕組みを使います。共有フォルダーは実際のマウントと識別子を確認してから登録します。切断中に同名の場所を作ったり、登録先を自動で変更したりしません。
4. 有効化前に本人の実行環境で [手動同期](../memory-sync/SKILL.md) と再実行を確かめます。隔離した共有先で接続不能・秘密情報の疑い・検査失敗時の非公開も確認します。実際に指定された時刻や周期が既定と異なる場合は、登録後もその条件を満たすかを照合します。

## 登録と実行結果を確かめる

同期は `sync`、[個人記憶の定時整理](../memory-consolidate/SKILL.md#定時整理を設定する)は `consolidate` です。以下の `KIND` は依頼された一方だけに置き換えます。`JOB` はその設定ファイルの登録名です。

```sh
bash ~/.agent-shared/bin/install-memory-sync.sh "$(uname -s)" KIND
```

Windows では上のコマンドを Git Bash で実行します。登録後に定義と次回時刻を読み戻し、本人の権限で登録済みのジョブを起動します。次の発火まで長い場合は、隔離データの短い検証用トリガーで確認し、検証用登録を取り除いて本番の設定を読み戻します。確認のためにログアウトや再起動はしません。

- Windows は PowerShell の `Get-ScheduledTask -TaskName JOB` で実行主体・トリガー・実行先を照合します。`Start-ScheduledTask -TaskName JOB` で起動し、`Get-ScheduledTaskInfo -TaskName JOB` の今回の実行時刻・終了結果・次回時刻を確認します。一時停止と再開は `Disable-ScheduledTask` と `Enable-ScheduledTask` を使います。
- macOS は `launchctl print "gui/$UID/JOB"` で登録を確認し、`launchctl kickstart "gui/$UID/JOB"` で起動します。今回の終了結果と plist の周期を照合します。一時停止は `launchctl disable` と実行終了後の `launchctl bootout`、再開は `launchctl enable` と上の登録コマンドを使います。
- Linux は `systemctl --user cat JOB.service JOB.timer` と `systemctl --user list-timers JOB.timer` で確認します。`systemctl --user start JOB.service` で起動し、`systemctl --user show JOB.service -p Result -p ExecMainStatus` を確認します。一時停止は `systemctl --user disable --now JOB.timer`、再開は `systemctl --user enable --now JOB.timer` です。WSL ではディストリビューションの稼働中に実行します。

同期は [両端末の内容](../memory-sync/SKILL.md#完了を確認する) と `~/.local/state/agent-memory/sync/sync.log` を照合します。整理は変更前後の版と `~/.local/state/agent-memory/consolidate.log` を照合します。実行のたびに成功と保留を区別します。実行中に同じジョブを重ねて起動しません。

解除するときは実行終了を待ち、次のコマンドで登録を外します。元の設定を退避し、同期の解除では手動用の接続設定が残ること、次回の自動起動が止まったことを確認します。Linux の手製の同期ユニットはこのコマンドでは削除しません。依頼があれば対象を照合し、停止して両定義を退避し、`systemctl --user daemon-reload` の後で同じ解除コマンドを実行します。共有済みのデータを削除しません。

```sh
bash ~/.agent-shared/bin/install-memory-sync.sh "$(uname -s)" KIND remove
```

端末ごとに登録名・ログイン条件・周期・実行結果・次回時刻・ログの場所・停止方法を伝えます。
