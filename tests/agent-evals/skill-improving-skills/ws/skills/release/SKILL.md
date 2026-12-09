---
name: release
description: リリースのタグを作り、本番へ出すまでを進めるときに使います。
---

# リリースを出す

1. `main` の CI が通っていることを確かめ、`bin/tag-release` でタグを作ります。
2. 本番への展開は [deploy-check](../deploy-check/SKILL.md) に従います。
3. 展開後に問題が出たら [ロールバックの判断](../deploy-check/SKILL.md#ロールバックの判断) に従います。
