---
name: skill-source-overrides
description: 外部 plugin・system skill の本文や同梱 helper を使う前に、現在の配布版で使える検証済みの修復版を確認します。
---

# 配布 skill の有効な版を選ぶ

これから使う skill について、現在の catalog または plugin metadata から元の SKILL.md か plugin root の実パスを取得し、`SKILL_PATH` に設定します。

```sh
python3 "$HOME/.agent-shared/bin/resolve-skill-source.py" "$SKILL_PATH"
```

同じ作業で配布元と registry の状態が変わらなければ結果を再利用できます。配布元の設定で明示的に無効なら、cache や修復版が残っていても読み込みません。有効な別の手順で作業を続けます。

## 結果を使う

- `overridden: true` なら、返された `path` の本文を読みます。同梱の参照・helper は参照元ファイルからの相対パスで読み、元版と混ぜません。`CLAUDE_PLUGIN_ROOT` や `<plugin_dir>` を使うコマンドには、返された `package_root` を明示します。呼出元全体の環境、App の接続、元 plugin の権限・承認範囲は維持します。
- 準備済みの修復は、解決コマンドが同じ配布系列の新版を基に三者比較で移植し、構文と登録済みの動作検証を通します。`upstream-fixed` は元配布が修正を取り込んだ状態です。`no-registry` と `unregistered` では元配布を使います。
- 旧形式の登録で `upstream-changed` が出たら[修正の準備](references/maintaining-repairs.md)を行います。衝突・検証失敗・修復版の欠落は、理由と対象ファイルを確認し、同じ手順で解消します。失敗時に元版や古いコピーへ切り替えません。private 保存先への書込権限が足りない場合は、指定先への通常の承認を求めます。

## 登録を管理する

修復の更新・解除や動作検証の追加・変更にも[修正の準備と更新](references/maintaining-repairs.md)を使います。vendor cache は編集しません。`${AGENT_SKILL_OVERRIDES_DIR:-$HOME/.agent-shared/skill-overrides}/registry.json` は private な実行設定です。接続先や権限の変更を承認するものではありません。自前版のないホストでは元配布を無効化しません。
