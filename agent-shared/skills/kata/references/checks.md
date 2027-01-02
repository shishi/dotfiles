# 変更と検証を記録する

司令塔は `python3 ~/.agent-shared/bin/kata-record.py` の標準入力に JSON を 1 件ずつ渡します。作業内容や秘密情報を識別子に入れません。作業中の各段階で得た証拠と、最終版で成立する結果を区別します。

## 変更前に結果を登録する

今回の作業に固有の `run_id` を決めます。`harness` は使用中の `codex`・`claude`・`agy`・`opencode` に合わせます。環境変数から会話を特定できない場合は、現在の会話の `session_id` も渡します。

`required_checks` には最終版でも確認する結果を一つずつ登録します。次は保存機能の例です。

```json
{"run_id":"example-01","harness":"codex","playbook":"kata","status":"running","required_checks":["save","reload"]}
```

返された会話と項目を照合します。結果を追加するときは同じ `run_id` に新しい `required_checks` を登録します。

## 手順とコミットごとにその版の証拠を残す

整理前と整理後に、それぞれ対象を次に変更する前に記録します。タスクに版・実際の操作・テスト結果・原文との照合結果を残します。期待した失敗もここに記録します。保存機能の検証を通した場合は次のように送ります。整理後には `steps` を `step1-after` に替え、新たな実行結果を渡します。

```json
{"run_id":"example-01","steps":["step1-before"],"checks":{"save":{"status":"pass","targets":["src/main.py"],"evidence":"実行記録のパス","line":42}}}
```

- 記録する各項目に別々の検査と対象ファイルを対応づけます。コマンドは失敗したら異常終了し、成功したら確認結果を出力します。返った `outstanding` に今回検証した項目が残っていれば、証拠と対象版を確認します。未提出の項目はこの段階では残ります。
- Codex・Claude Code・Antigravity では検証した会話の実行記録と、コマンド完了の行番号を指定します。行番号は 1 から数えます。OpenCode は `evidence` と `line` の代わりに、シェル実行結果の `message_id` と `call_id` を使います。
- 委譲先が検証した場合は、先に `{"run_id":"worker-01","parent_run_id":"example-01","harness":"codex","session_id":"委譲先の実際の会話ID"}` の各値を実際の担当に合わせて登録します。親の `checks` 内の該当する項目に `"source_run_id":"worker-01"` を加え、子の記録を指定します。

## 最終版を確認する

各段階の記録は追記されます。終了時の `checks` には最終版で成立する全項目の証拠だけを渡します。記録後にファイルを更新した場合は、そのファイルに関係する項目を最終版で検証し直します。削除が要件なら、残る呼び出し元や管理対象の一覧を検査し、削除後も存在するファイルを `targets` に指定します。

同じ `run_id` に `checks`・`tests.status`・`acceptance` をまとめて渡します。自動テストが該当しない変更でも、先に決めた手動テストを実施し、期待値と実際の結果を記録します。`tests.status` は適用する自動・手動テストの結果です。`acceptance` は依頼の合格条件との照合結果です。独立受入が必要な場合はその判定も含めます。

すべて通ったときだけ両方に `pass` を指定し、`status` を `done` にします。失敗は `fail`、必要な証拠を取得できなければ `unavailable` とし、未完了を `partial` として残します。返された判定と `outstanding`・`issues` を確かめます。

## 中止と再開

本人が中止したら `cancelled`、承認や認証を待つときは `blocked` を指定します。未達の項目は残します。該当するイベントがあれば、同じ会話で作業を開始または再開した後のイベントを次の例のように添えます。

```json
{"run_id":"example-01","status":"cancelled","pause":{"reason":"user_stop","evidence":"実行記録のパス","line":55}}
```

Codex の割り込みは `user_stop`、実行や編集の承認要求は `approval_required` です。Claude Code の認証エラー 401 は `authentication_required` です。該当イベントのない場合、終了時に理由の再確認を一度求められます。中止や保留を守り、同じ状態を再登録せずに終了します。本人が再開したら同じ記録を `running` に戻します。
