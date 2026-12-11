---
name: secrets-scan
description: commit・外部送信の前や /secrets-scan の指定時に、未コミット変更と呼出元が渡す差分・本文・CLI 入力を gitleaks で検査します。
---

# 秘密情報を検査する

呼出元が検査の時点と送信・commit の対象を決めます。単独でも任意の時点で実行できます。全対象を読み取って gitleaks で検査し、設定した規則での検出がゼロの場合だけ通過します。個人の機器名・パス・作業メモなどの公開適否は [writing-prose](../writing-prose/SKILL.md) に従い、レビューでは spec-scope でも確認します。

## 対象

- **作業ツリー**。Git repo では HEAD からの staged・unstaged の変更と untracked ファイルを調べます。部分的に stage したファイルは、index と作業ツリーの内容をそれぞれ検査します。シンボリックリンクは Git が収録するリンク先のパス文字列を読みます。
- **追加するファイル**。送信・commit 対象のうち上の検査に現れないものは、通常ファイルにして絶対パスを渡します。基準版からの commit 済み差分は `git diff <基準版>..HEAD` を repo 外に書き出します。PR の差分と本文、issue など Git 外の本文、外部 CLI に渡すプロンプトや入力も対象です。追加ファイルにシンボリックリンクを指定すると検査は停止します。
- **渡したファイルだけを調べる場合**。固定した対象に手元の未コミット変更を含めない場合（他者の PR だけのレビューなど）と Git repo 外では、`--files-only` と対象の絶対パスを渡します。

## 検査する

1. Git repo 内のどのディレクトリからでも、次のコマンドで未コミット変更を検査できます。

   ```bash
   bash ~/.agent-shared/bin/scan-agent-secrets.sh
   ```

   追加ファイルの絶対パスを引数に並べます。作業ツリーも含める場合は一つ目、渡したファイルだけを調べる場合は二つ目を実行します。

   ```bash
   bash ~/.agent-shared/bin/scan-agent-secrets.sh "$diff_file" "$body_file"
   bash ~/.agent-shared/bin/scan-agent-secrets.sh --files-only "$diff_file" "$body_file"
   ```

2. 検出箇所を除去・置換し、読取・実行エラーは原因を解消してから再検査します。gitleaks がなければ [missing-tools](../missing-tools/SKILL.md) の手順で導入します。Nix を使えない Windows では Scoop（パッケージ名は `gitleaks`）または winget を使います。継承する設定の読み取りには Python 3.11 以降を使います。必要なツールを導入できなければ検査を停止し、利用者に報告します。

## 誤検出を扱う

検出された値が秘密情報ではないと人が確認し、利用者が承認した場合に限り、repo ルートの `.gitleaks.toml` に例外を 1 件追加します。検出した規則の `RuleID` と同じ `id` を持つ `[[rules]]` の下に `[[rules.allowlists]]` を追加し、既存の継承設定・規則・例外を残します。

repo ルートに `.gitleaks.toml` を新設すると、`GITLEAKS_CONFIG` や `GITLEAKS_CONFIG_TOML` で指定した設定より優先されます。既定の規則だけで検査している場合は `[extend]` の `useDefault = true` で引き継ぎます。環境変数の設定を使っている場合は、repo で共有できる同等の設定ファイルを `[extend]` の `path` で継承し、従来の規則と例外が適用されることを確かめます。設定の公開範囲を守りながら継承できない場合は、現在の設定を維持して理由を利用者に報告します。

次の例では `generic-api-key` が `docs/example.md` で検出したダミー値だけを除外します。`condition = "AND"` でパスと値の両方を照合し、それぞれの正規表現は `^` と `$` で囲んで完全一致にします。`.` など正規表現で特別な意味を持つ文字はエスケープします。

```toml
[extend]
useDefault = true

[[rules]]
id = "generic-api-key"

[[rules.allowlists]]
description = "Reviewed dummy API key for the documentation"
condition = "AND"
regexTarget = "secret"
paths = ['''^docs/example\.md$''']
regexes = ['''^QZJ_FKBGXPRV75931$''']
```

gitleaks 8.30.1 の全体の allowlist は、`condition = "AND"` があってもパスが一致するとファイル全体を検査対象から外します。

作業ツリーと index の検査では `paths` に repo ルートからの相対パスを指定します。引数で渡したファイルでは、そのファイル自体の絶対パスが照合対象です。書き出した差分では、差分に含まれる元のファイル名を `paths` の照合に使えません。承認された元のファイルに範囲を限定できない場合は、その理由と検出箇所を利用者に報告します。

例外を追加したら、一時 repo にダミー値を用意して検査します。指定ファイルの指定値だけが通過し、同じファイルの別の値と別ファイルの同じ値は引き続き検出されることを確かめます。
