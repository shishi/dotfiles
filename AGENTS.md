# dotfiles

シェル、エディター、ターミナル、AI エージェント (Claude Code・Codex) の設定を管理するリポジトリです。公開リポジトリなので、個人のマシン名、私的なパスや接続先、認証情報を書き込みません。

## 作業の進め方

- このリポジトリは master 1 本で開発します。タスク用の worktree やブランチは作らず、master の checkout で直接変更して commit します。
- 同じ checkout で別のセッションも作業するため、自分以外の未コミット変更が残っていることがあります。commit するのは自分の変更だけにし、ほかの変更は戻さずに残します。
- `setup.sh` は各設定をホームディレクトリへ symlink で配備するので、編集は配備先のファイルにそのまま反映されます。ツールへの適用には、再読み込みや再起動、hook の信頼し直しが必要な場合があります。
- commit 時の検査は pre-commit hook が行います。対象は可搬性・競合マーカー・gitleaks・既存ファイルの改行コード・`claude/` と `codex/` の同期・skill のリンクと frontmatter・操作の判定ルールの生成物です。hook は `bash agent-shared/bin/install-dotfiles-hooks.sh` が `git rev-parse --git-path hooks` の示すディレクトリ (既定は `.git/hooks`) に写した版が動くので、`agent-shared/git-hooks/` を変えたら再実行します。
- エージェントの commit は、どの repo でも個人の git 設定の hook (`.gitconfig.*` の `hook.agent-commit-msg`・`hook.agent-pre-commit`) が件名と Markdown の表記を検査します。

## 変更するときの注意

- スクリプトは原則 sh / bash で書きます。それで難しい理由がある場合だけ python など普及した言語を使います。
- 新しいファイルの改行コードは同じ種類の既存ファイルに合わせ、特に理由がなければ LF にします。
- `codex/config.toml` は Codex 自身も書き換えます。clean フィルターが端末ごとの値を除きますが、commit 前に差分に余計な行が混ざっていないか確認します。
- `codex/hooks.json` の hook を追加・変更すると、利用者が Codex の `/hooks` で信頼し直すまで動きません。
- skill を編集する前に[由来と編集先](docs/agents.md#skill-の由来と編集先)を確かめます。外部から本文や節を取り込むときは、取り込み時に出典を残します。

## テスト

テストは手動で実行し、変更した仕組みに関係するものを走らせます。`agent-shared/hooks/*.test.sh` と `tests/` にあります。nvim 用の `.lua` は各ファイルの先頭に書いたコマンドで実行します。
