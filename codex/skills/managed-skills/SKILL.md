---
name: managed-skills
description: GitHub 配布の単体 skill を Claude Code・Codex に導入するときや、managed-skills.sh で登録状況の確認・同期・削除・fork をするときに使います。
---

# 外部 skill を導入・管理する

`bash ~/.agent-shared/bin/managed-skills.sh list` で配備先ごとの状態を確認します。`installed` は管理用マーカーと `SKILL.md` の両方がある状態です。同名の skill があれば[由来と編集先](../../../docs/agents.md#skill-の由来と編集先)を調べます。配備先は dotfiles を指すため、上書きを招く `npx skills add`・`npx skills update` などの `skills` CLI や、`gh skill install`・`gh skill update` の直接実行を避けます。

## 登録・同期・削除を選ぶ

次の引数を `bash ~/.agent-shared/bin/managed-skills.sh` に渡します。

| 引数 | 結果 |
|---|---|
| `add OWNER/REPO SKILL` | 自動取得の manifest に登録して全件を同期します。既定は両 CLI です。片方だけに導入する場合は末尾に `claude` または `codex` を付けます。 |
| `sync` | 登録済みの全件を同期し、導入済みのものも更新します。`setup.sh` もこの同期を呼びます。 |
| `remove NAME` | manifest の登録と管理対象のコピーを削除します。 |
| `fork NAME` | 全導入先の本文を Git 管理に移して編集できます。対象を絞るには末尾に `claude` または `codex` を付けます。 |

`fork` は対象の本文から GitHub CLI の更新用メタデータを外し、元のリポジトリと取り込んだ範囲を `skills/<名前>.skill-source` に記録します。fork を Git に収録するときは本文と出典ファイルを一緒に stage します。[出典表](../../../docs/agents.md#skill-の由来と編集先)は自動生成されます。

## 導入しない skill

次の用途は既存の手段で扱います。`add` で入れ直しません。

| 配布元 | skill | 使う手段 |
|---|---|---|
| mattpocock/skills | grill-me | grilling |
| mattpocock/skills | grill-with-docs | grilling と domain-modeling |
| humanlayer/skills | show-me | 図や要約は skill の指定なしで書けます。 |
