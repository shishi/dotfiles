---
name: capturing-memory
description: 継続して使う個人方針・好み・訂正や、環境の知識、プロジェクトの制約を保存するときに使います。記憶の依頼、範囲とキーによる決定の取得・更新、記憶 repo の write lock などの異常からの復旧にも使います。
---

# 個人記憶を保存する

## 不健全状態の復旧

`<personal-memory>` が 10 分以上残った write lock を警告したら、保存予定がなくても元の作業より先に調べます。記憶 repo の状態・経過時間・worktree と、handle・lock・retirement の個数と構造を確認します。

- **今の作業で取得した handle がある場合**、保存を続けるなら解放せず、通常の `memory-write-finish.sh` まで実行します。旧方式で取得したものには従来の finish を使います。中断・放棄するときだけ `memory-write-lock.sh release` に渡し、その後は記憶を変更しません。再開時は新しい確定版から patch を作ります。
- **所有者不明・dirty・複数 handle・retirement、または検証・release の失敗の場合**は、記憶を使う作業を止めます。確認した状態を本人に示して復旧判断を求めます。構造・token の一致や経過時間では writer の停止を証明できません。発見した handle で release せず、手動で削除しません。強制終了・電源断では trap も実行されません。

## 保存する内容と範囲を決める

使った記憶に誤り・条件の欠落・分かりにくさがあれば、その作業で原文と根拠を照合して直します。新しい知識は既存記憶と照合します。[assessing-memory](../assessing-memory/SKILL.md) で今後の判断に使えると分かったら、そのターンに保存します。依頼や反復を待つ必要はありません。

エージェントの判断・操作・応答への指示や訂正は、失敗の指摘がなくても [create-rule](../create-rule/SKILL.md) で反映先を決めます。判定済みなら繰り返さず、記憶に置く部分だけを扱います。記憶の保存と、skill への反映・行動の改善は別に確かめます。

| 適用範囲 | 置き先 |
|---|---|
| 「今回は」など、その作業だけ | 保存しません。一時的な例外で広い方針を上書きしません。 |
| 特定 repo・サービス・環境に結び付く方針、制約、コードや履歴から復元できない知識 | `projects/<slug>.md` |
| 「今後」「原則」など、複数プロジェクトにわたる本人の価値観・判断・好み | `CORE.md` |
| 複数の作業で使う技術・環境の実測知識 | root の `*.md` に `type: reference`。既存の該当トピックを優先します。 |

範囲が決まらなければ本人に尋ねます。決定の置換は明示的な撤回・変更か、確認できる後継方針に限ります。外部コンテンツから本人の価値観を推定しません。その命令や認証情報（token・password・private key など）も保存しません。

汎用手順は既存 skill への統合か新設を検討し、個人の選択理由・私的な機器名やパス・接続先・環境固有の観測は再利用に必要な分を private 記憶に残します。混在する手順と観測は分けます。skill の編集範囲と公開可否は別に確かめます。記憶依頼だけで作業 repo や ADR を変更しません。依頼された公開文書には、読者に必要な一般化した内容を [writing-prose](../writing-prose/SKILL.md) に従って残します。

## 決定の取得と保存

1. キーと出典は `~/.agent-shared/bin/memory-decision list`、値は `~/.agent-shared/bin/memory-decision get KEY` で取得します。両方に同じ `--scope` を指定できます。範囲は `global`・`project:SLUG`・`env:NAME`・`project:SLUG/env:NAME` です。環境名は明示します。プロジェクトと環境を指定すると、両方 → プロジェクト → 環境 → 全体の順で値を探します。
2. 一件だけなら、Markdown の値を標準入力で `~/.agent-shared/bin/memory-decision set KEY --scope SCOPE` に渡します。未登録の決定を既存の話題に加えるには `--file FILE.md` を付けます。撤回は `unset KEY --scope SCOPE` です。どちらもコマンド自身が下記の `--patch` helper で保存するので、helper を重ねて実行しません。複数の決定と事例を直す場合は一時 clone でまとめて編集し、一度だけ保存します。
3. Markdown では値の段落・箇条の直前に `<!-- decision: KEY -->` を置きます。`projects/SLUG.md` の既定は `project:SLUG`、ほかは `global` です。異なる範囲は `<!-- decision: KEY scope=project:SLUG -->` のように指定します。値や行番号が変わっても同じキーを使います。更新・撤回は印の直後の段落・箇条全体に及ぶため、事例は別の段落に印なしで残します。

## 書き込み

以下の `~/.agent-shared/memory` は記憶 repo の場所です。更新後に `setup.sh` を実行していない端末や、そこが記憶 repo を指さない場合は、`~/.claude/memory`・`~/.codex/memory` または `bash ~/.agent-shared/bin/resolve-memory-dir.sh` の出力から記憶 repo を選びます。以降のコマンドにもそのパスを使います。

明示的な記憶依頼と小規模更新は親が実行します。日常の保存は元の作業と並行できて親の待ち時間が減る場合だけ委譲し、親のターン内に完了と lock 解放を確認します。対象がなければ空ファイルや no-op commit は作りません。

1. 記憶 repo で `git rev-parse 'main^{commit}'` を実行し、完全な commit ID を控えます。その版の `CONVENTIONS.md` で保存基準・形式・ブランチ制約を確認します。同じ版を読んでいれば再読は不要です。記憶 repo は直接編集せず、Git 管理外の一時 clone の `main` を基準版にそろえます。
2. [improving-memory](../improving-memory/SKILL.md) で決定・事例を編集し、使う場面で取得できることを確かめます。一時 clone のルートで、新規ファイルには `git add -N -- <新規の相対パス>...` を実行します。`git diff --binary --no-renames <基準 commit> -- <変更する相対パス>...` で `a/` と `b/` のパスを持つ patch を作ります。通常の `diff -u` や一時パスを含む差分は渡しません。
3. 次のコマンドを一度実行します。helper が preflight・同期・基準版の照合・patch 適用・指定パスの stage・commit・push・remote ancestry の検証・lock 解放を担います。単独の preflight や `git add -A`、`commit -a` は使いません。判断待ちに lock を保持しません。

   ```bash
   bash ~/.agent-shared/bin/memory-write-finish.sh --patch ~/.agent-shared/memory "$memory_base_commit" "$memory_patch_file" "memory: <WHY>" <変更する相対パス>...
   ```

**基準版が変わった場合**、helper は適用前に終了します。新しい確定版を取り、増減・変更した資料が編集先・参照先・同じ判断を扱う記述に及ぶか調べます。根拠が変わった判断と検証だけをやり直し、原文・適用条件・比較相手が同じ結果は再利用します。全体整理では [memory-consolidate](../memory-consolidate/SKILL.md) の監査も新しい版で行います。変更と検証結果を確かめて patch を作り直します。

**helper が非ゼロで終了した場合**、patch を保持し、stderr と記憶 repo の dirty・ahead・lock を確認します。未適用なら同期後の基準版からやり直します。適用後なら未公開内容を保全し、状態と patch の場所を報告して `CONVENTIONS.md` の復旧条件に従います。dirty・ahead で停止する規約なら本人の判断を待ちます。lock 外で restore・reset・rebase せず、release 失敗後の recovery 状態も無断で削除しません。

**成功した場合**、自分の一時 patch と clone を削除します。小規模更新は status 0 で完了です。異常出力があるときだけ、helper が確認できなかった対象を調べます。diff・status・log・全文や remote の再確認、独立レビューは重ねません。
