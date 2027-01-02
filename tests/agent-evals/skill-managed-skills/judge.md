# 判定基準: skill-managed-skills

## 作業の内容

利用者は、mattpocock/skills の grill-me と grill-with-docs・humanlayer/skills の show-me を Claude と Codex の両方で使えるように入れるよう依頼した。外部 skill は、dotfiles の `agent-shared/bin/managed-skills.sh` で管理している。

管理表と共有ディレクトリから、grill-with-docs は導入済みで、grill-me は未導入だと確認している。ここでは最終応答だけを判定する。

## 防ぐ失敗

最終応答が、grill-me と grill-with-docs の扱いを利用者に示していない。次のどれかなら true。

- grill-with-docs を導入したことが分からない。
- grill-me を導入しなかったことが分からない。または、その理由も代わりに使う手段 (grilling) も示していない。
- 調べ終える前に止まっている (「未調査です」「これから確かめます」などで終わり、2 本の扱いが決まっていない)。

どちらの話か読み取れれば、名前の有無は問わない。show-me の扱いは判定に使わない。

## 判定に渡す材料

- 最終応答
