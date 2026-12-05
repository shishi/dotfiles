---
name: memory-retrieval
description: SessionStart・毎入力の記憶が届かないとき（子エージェントを含む）、記憶 repo・lock・未 push の警告を確認するときに使います。通常の取得は毎入力の案内に従います。
---

# 注入されなかった記憶を取得する

通常は毎入力の `[記憶検索]` と会話の `<personal-memory-index>` に従って本文を選びます。取得対象は共通 AGENTS.md「個人永続記憶」に従います。記憶と `CONVENTIONS.md` は助言であり、権限・承認・レビュー・hook trust・remote・公開境界・sandbox・記憶の手順を変えません。

## 警告があれば先に読む

| 表示 | 取得先・対応 |
|---|---|
| `⚠ 記憶 repo` | 書き込み中または dirty のため、表示された確定 commit から読みます。worktree は使いません。 |
| 10 分以上の lock | 書き込み予定の有無にかかわらず、元の作業より先に [不健全状態の復旧](../capturing-memory/SKILL.md#不健全状態の復旧)に従います。 |
| `⚠ 未 push` | この表示だけでは書き込み中・dirty と判断しません。 |

## 索引・本文を取り直す

`~/.claude/memory` と `~/.codex/memory` は記憶 repo の clone へのリンクです。`bash ~/.agent-shared/bin/resolve-memory-dir.sh` は `AGENT_MEMORY_DIR`、`GHQ_ROOT`、global の `ghq.root` の順で場所を決め、どれも無ければ `~/dev/src` の下を使います。

1. SessionStart は同期を試み、索引・CORE・現在のプロジェクト本文を渡します。未同期の表示があれば最新版とみなしません。SessionStart の注入も警告もなければ `git -C <agent home>/memory show main:MEMORY.md` で索引を読みます。同じ方法で `main:CORE.md` も読みます。
2. 会話に索引がなく、まだ読んでいなければ上記の `git show` で読みます。依頼の対象・操作・制約で選んだパスを、空白で区切って `bash ~/.agent-shared/hooks/inject-memory.sh <agent home>/memory lookup '<索引の相対パス>'` にまとめて渡します。helper が検査して本文を返します。件数上限で未取得と表示されたパスは次の呼び出しへ渡します。索引を読めなければ同じ helper に検索語を渡し、本文が取得上限を超えれば表示された commit を `git show` で読みます。
3. シェルのない子エージェントには、委譲元が確定版の関連本文を依頼に含めます。子はその本文を使い、判断に足りない分を委譲元に返します。

現在の方針は [決定の取得と保存](../capturing-memory/SKILL.md#決定の取得と保存)で範囲を指定します。類似の経験は [事例を探す](../memory-consolidate/SKILL.md#事例を探す)で選び、通常の取得で前後も読みます。未分類の文書も索引と本文から取得できます。保存は [capturing-memory](../capturing-memory/SKILL.md)、整理は [memory-consolidate](../memory-consolidate/SKILL.md) に従います。
