---
name: leaf-preview
description: Markdown や Mermaid の描画結果を会話の画面にインラインで表示するときに使い、Leaf で描画します。
---

# Leaf の描画結果を会話に表示する

1. 会話で指定された Markdown を選び、特定できない場合だけファイルを尋ねます。草稿なら作業用 Markdown ファイルに保存し、既存文書は上書きしません。Mermaid の場合は元の `mermaid` コードブロックを含めます。
2. `leaf --version` と `leaf --help` で実行版とオプションを確認します。同じ環境・版なら一度で十分です。未導入・起動失敗は `missing-tools` で調べます。
3. 引用符で囲んだ絶対パスを渡し、標準出力へ描画します。表示先に幅を合わせ、指定がなければ 100 から始めます。

```sh
leaf --inline plain:100 "/absolute/path/to/document.md"
```

インライン表示は描画した時点の結果です。会話には制御文字を含まない `plain` の実行結果を加工せず返します。表や ASCII で描いた Mermaid 図の桁を保つには `text` コードブロックで囲みます。長い文書は必要な部分を抜粋と明記します。編集後は同じファイルを再描画します。

呼び出し例は `docs/design.md を Leaf で描画して見せて` や `この Mermaid 図を描画して会話に表示して` です。TUI・ブラウザー・別のアプリやペインでのライブ表示は開きません。色対応の端末へ直接出す場合は `--inline ansi:100` も使えます。新しいオプションは実行版のヘルプと照合します。[Leaf の公式 README](https://github.com/RivoLink/leaf#usage)
