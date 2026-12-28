---
name: memory-retrieval
description: SessionStart・毎入力の記憶が届かないとき（子エージェントを含む）、記憶 repo・lock・未 push の警告を確認するときに使います。通常の取得は毎入力の案内に従います。
---

# 注入されなかった記憶を取得する

## SQLite の端末

`~/.local/state/agent-memory/` に `personal.active` または `personal.sqlite3` があれば、`~/.agent-shared/bin/memory-sqlite status` で版と整合性を確認します。次の「索引・本文を取り直す」の番号付き手順を使います。起動時の同期は不要です。`~/.agent-shared/memory` は引数のまま使えます。リンクの有無は問いません。DB の検査に失敗したら旧 Git に戻さず、[復旧手順](../../../docs/memory-sqlite.md)を確認します。

## 警告があれば先に読む

| 表示 | 取得先・対応 |
|---|---|
| `⚠ 記憶 repo` | 書き込み中または dirty のため、表示された確定 commit から読みます。worktree は使いません。 |
| 10 分以上の lock | 書き込み予定の有無にかかわらず、元の作業より先に [不健全状態の復旧](../capturing-memory/SKILL.md#不健全状態の復旧)に従います。 |
| `⚠ 未 push` | この表示だけでは書き込み中・dirty と判断しません。 |

## 索引・本文を取り直す

移行前の端末では、以下の `~/.agent-shared/memory` は記憶 repo の場所です。更新後に `setup.sh` を実行していない端末や、そこが記憶 repo を指さない場合は、`~/.claude/memory`・`~/.codex/memory` または `bash ~/.agent-shared/bin/resolve-memory-dir.sh` の出力から記憶 repo を選びます。以降のコマンドにもそのパスを使います。`bash ~/.agent-shared/bin/resolve-memory-dir.sh` は `AGENT_MEMORY_DIR`・`GHQ_ROOT`・global の `ghq.root` の順で場所を決め、どれも無ければ `~/dev/src` の下を使います。

1. 移行前の SessionStart は同期を試み、索引・CORE・現在のプロジェクト本文を渡します。未同期の表示があれば最新版とみなしません。SessionStart の注入も警告もなければ `bash ~/.agent-shared/hooks/inject-memory.sh ~/.agent-shared/memory lookup MEMORY.md` で索引を読みます。同じコマンドの末尾を `CORE.md` に替えて全体方針も読みます。
2. 会話に索引がなく、まだ読んでいなければ上記の `lookup` に `MEMORY.md` を指定して読みます。依頼の対象・操作・制約で選んだパスを、空白で区切って `bash ~/.agent-shared/hooks/inject-memory.sh ~/.agent-shared/memory lookup '<索引の相対パス>'` にまとめて渡します。helper が検査して本文を返します。件数や合計文字数の上限で未取得と表示されたパスは次の呼び出しへ渡します。索引を読めなければ同じ helper に検索語を渡し、本文が取得上限を超えたら、表示された取得コマンドで検査済みの版の全文を読みます。
3. シェルのない子エージェントには、委譲元が確定版の関連本文を依頼に含めます。子はその本文を使い、判断に足りない分を委譲元に返します。

現在の方針は [決定の取得と保存](../capturing-memory/SKILL.md#決定の取得と保存)で範囲を指定します。類似の経験は [事例を探す](../memory-consolidate/SKILL.md#事例を探す)で選び、通常の取得で前後も読みます。未分類の文書も索引と本文から取得できます。保存は [capturing-memory](../capturing-memory/SKILL.md)、整理は [memory-consolidate](../memory-consolidate/SKILL.md) に従います。
