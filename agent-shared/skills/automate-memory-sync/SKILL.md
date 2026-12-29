---
name: automate-memory-sync
description: 個人記憶と作業履歴の端末間同期を自動化するよう明示されたときに、Windows・macOS・Linux のスケジューラーへ同期スクリプトを登録し、動作を確認します。登録済みの同期の確認・変更・停止にも使います。手動同期や自動化の相談では登録しません。
---

# 個人記憶と作業履歴を定期同期する

## 既存の同期を確かめる

登録の確認だけなら設定と直近の実行記録を読みます。停止・解除だけなら該当 OS の停止・解除手順を使います。いずれも同期を新たに起動しません。

1. [端末間の同期手順](../memory-sync/SKILL.md)で、実行する端末と利用者、同期相手、共有先、送受信してよい個人記憶と履歴のプロジェクトを確かめます。登録先の各端末で手動同期の成立を確認します。個人記憶の CLI は全文を扱うため、全文の共有が承認された場合に使います。
2. 指定された実行時刻・間隔とログイン条件を使います。指定がなければ必要な更新頻度、同期の実測時間、共有先が使える時間から決めて報告します。ログアウト中やスリープ中の実行は、依頼と端末の条件に照らして設定します。
3. 同期専用の登録名を決め、既存の登録と設定ファイルを確認します。内容が一致する既存の同期ジョブは再利用します。変更を依頼されたジョブは元の定義を保管して更新します。`memory-collector` のタスク・サービス・収集開始時刻・設定には手を加えません。

## スケジューラーから呼び出すスクリプトを用意する

- 利用者だけが書き換えられる端末内の場所に実行用スクリプトと設定を保存します。確認済みの Python、`memory-sqlite`、保存先、共有先の絶対パスを使い、作業ディレクトリと必要な環境変数を指定します。パスやプロジェクト ID は引数として個別に渡します。対話シェルの初期化、ドライブレターの割り当て、対話認証に依存する場合は、登録する実行主体で同じ場所へアクセスできるようにします。認証情報は OS や既存の認証手段で扱い、スクリプト・ジョブ定義・ログに書きません。
- 毎回、スケジューラーの実行主体から承認済みの共有先にアクセスできることを確かめてから同期します。マウントを使う場合はマウント先も照合します。切断時に同じパスへ空のローカル交換先を作ると、その端末だけが別の交換先を使うため、失敗として終了します。DB は端末内に置きます。
- 一つのスクリプトで、[検査した版だけを交換する手順](../memory-sync/SKILL.md#検査した版だけを交換する)を実行します。個人記憶の `sync-personal` と各プロジェクトの履歴の `export`・`merge` を順に実行します。共有先に書き出す前に端末内で展開検査し、検査した版だけを転送します。送信先や検査結果を確認できない場合は送信しません。競合は両方を保全して手動の統合に回します。独立した処理は続け、一部でも未達ならその回は失敗として返します。
- 閲覧権限を制限した端末内ログに、実行時刻、処理ごとの終了結果、個人記憶の世代、履歴の受信・送信件数を記録します。失敗時は失敗した工程と公開してよい原因を残します。本文や生のコマンド出力は保存せず、ログはサイズか期間を制限します。スケジューラーは同じジョブを重複起動しない設定にし、手動の即時実行にも登録済みのジョブを使います。
- 有効化前に、実行主体・作業ディレクトリ・環境変数を登録時にそろえて同期を実行し、各処理の終了結果と再実行を確かめます。隔離したデータと交換先を使い、共有先に到達できない場合、秘密情報に見える試験データが混ざった場合、検査自体に失敗した場合に公開されないことも確かめます。

## 実行する OS に登録する

### Windows

PowerShell の `New-ScheduledTaskAction`、`New-ScheduledTaskTrigger`、`Register-ScheduledTask` を使います。本人がログイン中に通常権限で実行する場合は `New-ScheduledTaskPrincipal` の `-LogonType Interactive -RunLevel Limited` を使います。`MultipleInstances` は `IgnoreNew` にします。実行ファイル・引数・作業ディレクトリを個別に設定し、空白や日本語を含むパスで引数の受け渡しを試します。[Microsoft のタスク登録](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/register-scheduledtask)、[実行主体](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtaskprincipal)、[実行設定](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/new-scheduledtasksettingsset)

画面を出さずに実行する場合は、例えば `pythonw.exe` でラッパーを起動します。`memory-sqlite` は標準入出力を使うため、ラッパーから `python.exe` の標準入力を `DEVNULL`、標準出力と標準エラーを `PIPE` につなぎ、`CREATE_NO_WINDOW` を指定して実行します。[Python の標準入出力](https://docs.python.org/3.14/library/sys.html#sys.__stdout__)、[子プロセスの起動設定](https://docs.python.org/3.14/library/subprocess.html#subprocess.CREATE_NO_WINDOW)

`Get-ScheduledTask` で実行主体・トリガー・実行先を読み戻します。`Start-ScheduledTask` で起動し、`Get-ScheduledTaskInfo` の今回の `LastRunTime`・`LastTaskResult`・`NextRunTime` と実行ログを照合します。停止は該当タスクの `Disable-ScheduledTask`、登録解除は `Unregister-ScheduledTask` を使います。更新時は定義の控えを取って実行終了後に登録を更新します。解除時も実行完了を待ちます。[Microsoft の実行情報](https://learn.microsoft.com/en-us/powershell/module/scheduledtasks/get-scheduledtaskinfo)

### macOS

`~/Library/LaunchAgents` に同期専用の plist を置きます。`Label` に登録名を設定します。`ProgramArguments` に実行ファイルの絶対パスと引数を並べ、周期には `StartInterval` または `StartCalendarInterval` を使います。スリープ中に過ぎたカレンダー実行は復帰時にまとめて一度実行されます。ログイン中の本人の GUI ドメインで作業します。登録済みのラベルを更新する場合は新定義の検査後、実行終了を待って旧定義を `launchctl bootout "gui/$uid/$label"` で外します。再登録に失敗したら控えを戻し、元の定義を登録し直します。`plutil -lint "$plist"` が通った定義を `launchctl bootstrap "gui/$uid" "$plist"` で登録します。`uid` は本人の `id -u` で得ます。[Apple の LaunchAgent](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/CreatingLaunchdJobs.html)、対象端末の `man launchctl` と `man launchd.plist`

`launchctl print "gui/$uid/$label"` で実効設定を読み戻します。`launchctl kickstart "gui/$uid/$label"` で起動し、今回の終了結果と実行ログを確認します。停止・登録解除時は実行完了を待ち、`launchctl bootout "gui/$uid/$label"` の後に plist を `LaunchAgents` の外へ退避します。ファイルが残ると次のログインで読み込まれます。

### Linux・WSL

systemd のユーザーマネージャーが動く環境では、`${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/` に `Type=oneshot` の `.service` と同名の `.timer` を置きます。サービスの `ExecStart` に絶対パスの実行先を指定し、タイマーを `timers.target` に組み込みます。定刻で起動する `OnCalendar=` を使い、タイマー停止中の実行を補う必要がある場合は `Persistent=true` を設定します。`systemctl --user daemon-reload` の後に `systemctl --user enable --now agent-memory-sync.timer` でタイマーを有効化します。[systemd.timer の仕様](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)

`systemctl --user cat agent-memory-sync.service agent-memory-sync.timer` と `systemctl --user list-timers` で定義と次回時刻を読み戻します。`systemctl --user start agent-memory-sync.service` で起動し、`systemctl --user show agent-memory-sync.service` の `Result`・`ExecMainStatus` と今回の実行ログを照合します。停止・登録解除時は `systemctl --user disable --now agent-memory-sync.timer` で今後の起動を止め、実行完了を待ちます。登録解除では定義を退避し、再度 `daemon-reload` します。[systemctl の仕様](https://www.freedesktop.org/software/systemd/man/latest/systemctl.html)

systemd がない Linux では利用中のユーザースケジューラーを確認します。稼働中の cron を使う場合は、既存エントリを保ったまま本人の crontab に同期ジョブを追加します。ほかの経路との同時起動をロックで防ぎ、cron が同じジョブを起動した結果をログで確認します。停止時は登録した行だけを取り除きます。[Cronie の crontab 仕様](https://man7.org/linux/man-pages/man5/crontab.5.html)

WSL のタイマーはディストリビューションが稼働している間に使えます。停止中にも開始する依頼なら、Windows のタスクから `wsl.exe --distribution <名前> --user <利用者> --exec <Linux 側スクリプト>` を実行します。同じ DB に対し Windows と WSL の両方から起動する設定を重ねず、DB は WSL のローカル領域に置きます。[Microsoft の WSL と systemd](https://learn.microsoft.com/en-us/windows/wsl/systemd)、[WSL のコマンド](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)

## 登録した入口で結果を確かめる

対象端末ごとに、予定の実行主体・時刻・実行先が登録されていることと、再起動せずスケジューラーから同期が完了したことを確かめます。終了コードに加え、共有先と両端末の同期結果を[手動の同期手順](../memory-sync/SKILL.md)に従って照合します。相手が書き出した後の取り込みと差分なしの再実行を確かめます。定期トリガーは次の発火で確認します。長く待つ周期なら、隔離した交換先で短い検証用トリガーを使い、検証用登録を取り除いた後で本番設定と次回時刻を読み戻します。収集の稼働と開始時刻も登録前の状態と照合します。

結果を報告するときは、端末ごとに設定した周期とログイン条件、ジョブ名、同期結果、次回時刻、ログの確認先、停止・解除方法を伝えます。停止・解除の依頼では今後の起動が止まったことを読み戻します。同期ジョブの停止は共有済みのデータの削除を伴いません。
