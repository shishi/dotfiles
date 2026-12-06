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

人が秘密情報でないと確認し、利用者の承認を得た場合だけ、repo ルートの `.gitleaks.toml` の allowlist に追加します。

```toml
[extend]
useDefault = true

[allowlist]
description = "reviewed false positives"
paths = ['''docs/example\.md''']
regexes = ['''EXAMPLE_[A-Z_]+''']
```

`[extend]` の `useDefault = true` を省くと、この設定が gitleaks の既定の検出規則を置き換え、何も検出しなくなります (gitleaks 8.30.1 で確認)。検査コマンドは repo ルートの設定を読みます。`paths` は作業ツリー内の相対パスに一致します。repo 外へ書き出した差分の誤検出には `regexes` を使います。
