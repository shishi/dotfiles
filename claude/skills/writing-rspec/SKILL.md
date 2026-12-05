---
name: writing-rspec
description: RSpec のテストを追加・修正・レビューするときや、spec の共通化、let の配置を判断するときに使います。
---

# 各 example を上から読めるように書く

`describe` と、振る舞いに名前を付けた `it` を基本にします。各 example にローカル変数でデータと対象を用意し、準備・操作・対象を明示した `expect` の順に書きます。同じ準備や期待結果は必要なだけ繰り返せます。

```ruby
RSpec.describe Array, "#delete" do
  it "一致する要素を取り除く" do
    items = ["apple", "banana", "apple"]

    items.delete("apple")

    expect(items).to eq(["banana"])
  end

  it "一致する要素がなければ内容を変えない" do
    items = ["apple", "banana", "apple"]

    items.delete("orange")

    expect(items).to eq(["apple", "banana", "apple"])
  end
end
```

## 準備と期待結果を置く場所

- 条件を分けるときは `context` を使います。宣言を上書きするためだけに階層を増やしません。`let` / `let!` はローカル変数で読みやすく書けないときに限り、使う example の近くに置きます。親の宣言、別の `let` への依存、子での上書きを追わせません。
- `before` は example ごとの共通の環境準備に使います。`let` を減らすために固有の前提や操作を `before`、`subject`、独自ヘルパーへ移しません。`it { is_expected... }` に操作や対象を隠さず、`before(:all)` / `before(:context)` でデータや可変状態を使い回しません。
- 検証するやり取りは対象のインスタンスを明示します。`allow_any_instance_of` / `expect_any_instance_of` で依存関係を一括で置き換えません。
- 一つの操作に複数の期待結果があれば同じ example に並べます。複数の失敗を一度に知りたいなら `aggregate_failures` を検討します。準備の共有だけを目的に別の振る舞いを一つにまとめません。

追加機能は具体的な利点がある場合に選びます。共有 example・共有 context は使いません。`shared_examples` / `shared_examples_for` / `shared_context` と、`it_behaves_like` / `it_should_behave_like` / `include_examples` / `include_context` が対象です。メタデータによる自動適用など、別の方法で同じ共有を導入する例外も設けません。

## 既存 spec を直すとき

依頼範囲の共有定義を各 example に展開します。`let!` やフックを移す前にデータ生成・副作用・対象操作の順序を確かめます。各 example だけで元の条件・操作・期待結果を説明できるか読み直し、変更した spec を実行します。

シンプルな書き方は RSpec のリードメンテナーへの質問を参考にしています。共有を禁止するのはこの skill の方針です。[参考記事](https://qiita.com/jnchito/items/3a8d19fd9a30468cafd4)
