---
name: managed-skills
description: GitHub 配布の単体 skill を共有プールへ導入するときや、managed-skills.sh で登録状況の確認・同期・削除・fork をするときに使います。
---

# 外部 skill を導入・管理する

`bash ~/.agent-shared/bin/managed-skills.sh list` で共有プールでの状態を確認します。`installed` は管理用マーカーと `SKILL.md` の両方がある状態です。同名の skill があれば[由来と編集先](../../../docs/agents.md#skill-の由来と編集先)を調べます。配備先は dotfiles の共有プールを指すため、上書きを招く `npx skills add`・`npx skills update` などの `skills` CLI や、`gh skill install`・`gh skill update` の直接実行を避けます。

## 登録・同期・削除を選ぶ

次の引数を `bash ~/.agent-shared/bin/managed-skills.sh` に渡します。

| 引数 | 結果 |
|---|---|
| `add OWNER/REPO SKILL` | 自動取得の manifest に登録して全件を同期します。導入先は共有プールで、全ホストから使えます。片ホストだけを指定する導入は受けません。 |
| `sync` | 登録済みの全件を同期し、導入済みのものも更新します。旧版の片ホスト限定の登録は対象ホストの配備先へだけ同期します。`setup.sh` もこの同期を呼びます。 |
| `remove NAME` | manifest の登録と管理対象のコピーを削除します。 |
| `fork NAME` | 共有プールの本文を Git 管理に移して編集できます。ホストごとの部分 fork は受けません。 |

`fork` は GitHub CLI の更新用メタデータを外し、配布元と取り込み範囲を本文の隣の `<名前>.skill-source` に記録します。共有版は `agent-shared/skills/<名前>` で編集します。旧登録で特定の CLI だけが使う場合は `claude/skills/<名前>` または `codex/skills/<名前>` で編集します。配備先のリンクから編集結果をすぐに参照できます。[出典表](../../../docs/agents.md#skill-の由来と編集先)は自動生成されます。

## 導入しない skill

次の用途は既存の手段で扱います。`add` で入れ直しません。

| 配布元 | skill | 使う手段 |
|---|---|---|
| mattpocock/skills | grill-me | grilling |
| mattpocock/skills | grill-with-docs | grilling と domain-modeling |
| humanlayer/skills | show-me | 図や要約は skill の指定なしで書けます。 |
