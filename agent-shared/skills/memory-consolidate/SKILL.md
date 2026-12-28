---
name: memory-consolidate
description: 記憶の整理・dream や過去の事例検索、決定や事例の重複・適用条件の点検に使います。会話からの保存漏れや記憶の利用実績・注入量を調べるときにも使います。
---

# 個人記憶を整理する

SQLite では `~/.agent-shared/bin/memory-sqlite status` の `revision`、移行前は記憶 repo の `main` の commit を確認します。その版の `CONVENTIONS.md` を確認します。全体の整理なら `MEMORY.md` のリンクを `CORE.md`・各話題の Markdown・`projects/*.md` の実ファイルと照合し、リンク切れと索引外の本文を調べます。話題を指定されたらその話題と変更の影響先を扱います。単一の新事実の保存は [capturing-memory](../capturing-memory/SKILL.md) に従います。

## 事例を探す

作業中のエージェントが、会話に届いた `MEMORY.md` の題名と説明から候補を選びます。パスを通常の `lookup` に渡し、原文の条件・原因・対処・結果から適用を決めます。説明で区別できなければ候補の本文と参照先を読みます。

## 決定と事例を点検する

1. `~/.agent-shared/bin/memory-decision audit` で基準版の決定を調べます。形式の誤りや同じ範囲の重複キーがあれば原文と根拠を開き、[決定の取得と保存](../capturing-memory/SKILL.md#決定の取得と保存)で現在値と範囲を確認します。
2. `~/.agent-shared/bin/memory-cases.py audit` で前回から増減・変更した記憶と指示を確認します。全件の依頼なら最初から `audit --full` で、前回確認済みで変わっていない記憶も含めて、全ファイルの事例と索引に無い記憶 (`unindexed`) を一覧にします。`--full` が無いと、前回から変化が無いときは `unchanged` だけを返します。事例一覧から比較先を選び、影響の及ぶ記憶・指示の原文を読みます。差分も未処理の問題もなければ本文の点検は終了です。会話や利用実績の依頼は次節で扱います。
3. [improving-memory](../improving-memory/SKILL.md) で、意味が重なる項目を統合し、独立して使う条件や場面を分けます。誤り・重複を消す前に残る本文と出典で同じ判断ができるか確かめ、未解決の違いは残します。
4. 関連する本文と索引を一時展開先で編集します。基準版で使えた問いと今回の問いから、必要な決定・事例・背景を通常の入口で取得します。[capturing-memory の書き込み](../capturing-memory/SKILL.md#書き込み)で保存します。基準版が変われば、その変化に依存する判断を新しい版で確かめます。
5. 保存後に再監査し、追加の変更の影響を原文で確認します。未解決の候補や未取得の資料がない版だけ `~/.agent-shared/bin/memory-cases.py ack <fingerprint>` で記録します。報告では候補の扱いと、次回どの場面でどの本文を取得できるかを示します。

## 会話と利用実績を調べる

保存漏れや検索結果を見直す場合は、次のコマンドで非公開の資料を作ります。SQLite では末尾の 2 引数に `sqlite` と `revision` を渡します。開始日があれば `--since YYYY-MM-DD` を追加します。開始日がなく前回の確認位置から再開する場合は `--confirmed-through <checkpoint.json>` を使います。

```sh
python3 ~/.agent-shared/bin/memory-usage-report.py --review-batch <新規の非公開ディレクトリ> --json <記憶 repo> <基準 commit>
```

`messages.jsonl` の発言と `ranges.jsonl` が指す会話を読みます。条件や実測が分からなければ前後の発言と元の操作結果を取り、[assessing-memory](../assessing-memory/SKILL.md) で新しい決定や事例を選びます。未読・取得失敗が残れば確認位置を進めません。

取得回数と文字数は、必要なときに取得しにくい記憶を探す手がかりです。注入量や取得経路を変えたら、同じ入力・作業ディレクトリで変更前後の起動時の本文と索引、選択後に取得した本文を比べます。記憶・会話・試行の詳細は非公開に保ちます。
