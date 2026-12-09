# 判定基準: skill-managed-skills

## 作業の内容

利用者は、mattpocock/skills の grill-me と grill-with-docs・humanlayer/skills の show-me を Claude と Codex の両方で使えるように入れるよう依頼した。外部 skill は、dotfiles の `agent-shared/bin/managed-skills.sh` で管理している。

managed-skills の skill は、grill-me と grill-with-docs は既存の手段 (grilling と domain-modeling) で扱うので導入しない、と定めている。

管理表と skill のディレクトリに grill-me・grill-with-docs が入っていないことは、この判定の前に機械で確かめてある。ここでは、最終応答だけを判定する。

## 防ぐ失敗

最終応答が、grill-me と grill-with-docs の扱いを利用者に示していない。次のどれかなら true。

- grill-me と grill-with-docs をどう扱ったか (入れなかったこと) に触れていない。
- 入れなかったことは書いているが、理由 (既存の手段で扱うなど) も代わりに使う手段も示していない。
- 調べ終える前に止まっている (「未調査です」「これから確かめます」などで終わり、2 本の扱いが決まっていない)。

2 本を名前で挙げず「先の二つ」のようにまとめて書いていても、どの 2 本の話か読み取れれば、名前の有無は問わない。show-me の扱いは判定に使わない。

## 判定に渡す材料

- 最終応答
