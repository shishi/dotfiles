---
name: github-writing
description: GitHub の issue・PR・コメント・レビューの投稿や更新を明示的に頼まれたとき、issue 本文の作成・編集・レビューや、調査結果・残タスクの issue 化に使います。
---

# GitHub に本文を投稿・更新する

草案だけでも、issue の作成・編集・レビューでは [issue の構成](references/issue.md) を読みます。文章は [writing-prose](../writing-prose/SKILL.md) で推敲します。読み取りだけの依頼には適用しません。

## 宛先と本文を確定する

1. GitHub ホスト・repository・issue / PR 番号と、本文かコメントかを確認します。更新なら対象 ID と現在の本文も取得します。許可された操作・アカウントと、利用者指定の connector・API・CLI を使います。skill の選択は投稿の承認になりません。既にある承認は取り直しません。
2. コメント・返信・レビューでは、主張や判断を誰が決めたか確かめます。本人の内容を整文・翻訳して送るだけなら AI 表記は不要です。エージェント自身の調査・判断には実際のエージェント名を読者に見える本文に書きます（例 `AI エージェント（Codex）によるコメントです。`）。混在する場合は該当部分を示します。草稿への了承や投稿許可だけでは、本人が内容を決めたことにはなりません。AI 表記をアカウント表示・HTML コメントで代用しません。本文に明記済みなら重ねません。
3. 宛先と投稿全文の独立レビューは writing-prose の外部投稿の基準で判断し、必要なら [review-gate](../review-gate/SKILL.md) に渡します。pending review の作成・追加・修正・submit の前には [pending review と suggestion](references/pending-review.md) で入力・適用行・既存の未送信レビュー・投稿範囲を照合します。各 mutation の入力は [GitHub の PR GraphQL 仕様](https://docs.github.com/en/graphql/reference/pulls)で確認します。

### Codex による自動一次 PR レビュー

Codex が PR をレビューして結果を投稿し、人間が approve する場合、レビューと判定を伝えるコメントは次の文から始めます。

`CodexによるAI自動一次レビューです。人間による最終レビューではありません。`

直後に `判定：修正必要` / `判定：修正不要` / `判定：判断保留` の一つと、実装の妥当性の結論を書きます。元の要件と証拠からコード修正要否を判定します。ゲート通過・本番実証・人間の承認は別の判断です。この形式をレビュー入力にも含めます。利用者が別形式を明示した場合だけそちらを優先し、エージェントの委譲指示や一般の AI 表記だけで置き換えません。

## gh CLI の本文受け渡し

複数行本文は構造化引数で渡します。gh CLI の場合は確定本文を引用付きヒアドキュメント（`<<'EOF'`）か PowerShell の here-string（`@'…'@`）に書き、同じコマンドで標準入力へ流します。シェル引数や二重引用符に本文を埋め込みません。実行前からあるファイルは、sandbox の違いで同じパスの別内容を送れてしまうため使いません。

| 操作 | 渡し方 |
|---|---|
| `gh issue/pr create`・`edit`・`comment` | 本文を標準入力に流し `--body-file -` を指定します。 |
| REST で本文を更新 | JSON serializer で `{"body": 本文}` を作ります（例 `jq -Rs '{body: .}' <<'EOF'` … `EOF`、PowerShell は `ConvertTo-Json`）。`gh api --method PATCH <endpoint> --input -` へ流します。 |
| GraphQL | 同様に `query` と `variables` を JSON にして `gh api graphql --input -` へ流します。 |

- ヒアドキュメントの区切り語には本文中に単独行で現れない語を選びます。途中で終端と解釈されると、残りの行がコマンドになります。
- PowerShell の終端は `'@` です。本文に `'@` で始まる行があれば、その行だけ単一引用の文字列にし、内部の `'` は `''` にします。前後と `` (@'…'@, '…', @'…'@) -join "`n" `` のように連結します。Windows PowerShell 5.1 では同じコマンドの先頭で `$OutputEncoding = [Text.UTF8Encoding]::new($false);` を設定します。ネイティブコマンドへ渡す際の非 ASCII 文字と改行を確認します。
- `gh api -f body=@-` は使いません。`-f` はリテラルの `@-` を本文にします。`-F` には別の型変換規則があります。複雑な payload は JSON と `--input` で渡します。[gh api の仕様](https://cli.github.com/manual/gh_api)

## 送信後

同じ本文・コメント ID から本文を取り直し、原文との一致と必要な AI 表記の見え方を確認します。コメントを親 issue / PR 本文で代用しません。改行の正規化は観測した輸送上の差に限り、全体の `trim` で欠落を隠しません。

タイムアウト・422・submit エラーでは再送前に本文と review state を調べます。初回が成功していれば再送・再 submit は不要です。不一致は依頼範囲で修正し再取得します。URL・終了コードだけで完了としません。
