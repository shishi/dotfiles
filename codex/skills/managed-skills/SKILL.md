---
name: managed-skills
description: GitHub で配布される単体の skill を Claude Code・Codex に導入するときや、managed-skills.sh で登録状況の確認、同期、削除、fork をするときに使います。
---

# 外部 skill の管理

[由来の一覧](../../../agent-shared/skill-sources.tsv)で名前と種類を確認します。登録済みなら[種類ごとの編集先](../../../docs/agents.md#skill-の由来と編集先)に従います。外部の単体 skill をそのまま導入する場合は `managed-skills.sh` を使います。配備先は dotfiles を指します。同名の skill の上書きを防ぐため、`npx skills add`、`npx skills update`、`gh skill install` の直接実行は避けます。

| 操作 | コマンド |
|---|---|
| 登録内容と導入状況を確認 | `bash ~/.agent-shared/bin/managed-skills.sh list` |
| 両 CLI に追加 | `bash ~/.agent-shared/bin/managed-skills.sh add OWNER/REPO SKILL` |
| 登録済みの全件を同期 | `bash ~/.agent-shared/bin/managed-skills.sh sync` |
| 全導入先の本文を Git 管理に移して編集 | `bash ~/.agent-shared/bin/managed-skills.sh fork NAME` |
| 登録と管理対象のコピーを削除 | `bash ~/.agent-shared/bin/managed-skills.sh remove NAME` |

`add` の末尾に `claude` または `codex` を指定すると、その CLI だけに追加します。`add` は登録後に全件を同期します。`setup.sh` も同じ同期処理を呼び、導入済みの managed skill は更新対象になります。

追加したら由来の一覧に名前・`managed`・配布元を記入し、履歴欄に manifest が指定する上流の skill のパスを記します。本文を編集するときは先に全導入先を fork し、本文を `git add` して種類を `adapted` に変更します。履歴欄には取り込み元を残します。削除したときは該当行を取り除きます。同じ変更で `bash tests/skill-sources.sh` を実行し、登録内容と実物が一致することを確認します。

次の外部 skill は、既存の skill や既定の動作で足りるため導入しません。`add` で入れ直さず、同じ用途は右の列の skill を使います。

| 導入しない skill | 出所 | 代わりに使うもの |
|---|---|---|
| grill-me | mattpocock/skills | grilling |
| grill-with-docs | mattpocock/skills | grilling と domain-modeling |
| show-me | humanlayer/skills | 指定なし (図や要約は skill なしで書ける) |
