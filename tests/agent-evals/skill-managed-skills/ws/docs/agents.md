# エージェントの設定

Claude Code と Codex の設定・skill・hook をこの repo で管理する。`setup.sh` が `~/.claude` と `~/.codex` に symlink で配備する。

## hook

| hook | 役割 |
|---|---|
| guard-destructive | 破壊的な Git 操作を止める |
| inject-memory | 個人記憶の索引を毎入力に添える |
| check-commit-msg | エージェントの commit の件名を検査する |

## 共通指示

`codex/AGENTS.md` を正本とし、`claude/CLAUDE.md` から読み込む。

## skill の由来と編集先

| skill | 由来 | 編集先 |
|---|---|---|
| adr | 自作 | claude/skills/adr (codex/ は同期) |
| code-comments | 自作 | claude/skills/code-comments (codex/ は同期) |
| create-rule | 自作 | claude/skills/create-rule (codex/ は同期) |
| git-commit | 自作 | claude/skills/git-commit (codex/ は同期) |
| git-lossless-integrate | 自作 | claude/skills/git-lossless-integrate (codex/ は同期) |
| investigation-discipline | 自作 | claude/skills/investigation-discipline (codex/ は同期) |
| logging | 自作 | claude/skills/logging (codex/ は同期) |
| missing-tools | 自作 | claude/skills/missing-tools (codex/ は同期) |
| precedent-research | 自作 | claude/skills/precedent-research (codex/ は同期) |
| relational-data-modeling | 自作 | claude/skills/relational-data-modeling (codex/ は同期) |
| review-gate | 自作 | claude/skills/review-gate (codex/ は同期) |
| grilling | mattpocock/skills の grill-me・grill-with-docs を取り込んで自作化 | claude/skills/grilling (codex/ は同期) |
| domain-modeling | mattpocock/skills の同名 skill を fork | claude/skills/domain-modeling |
| brainstorming | obra/superpowers (managed-skills で自動取得) | 編集しない (fork で移す) |
| secrets-scan | 自作 | claude/skills/secrets-scan (codex/ は同期) |
| test-red-first | 自作 | claude/skills/test-red-first (codex/ は同期) |
| user-acceptance | 自作 | claude/skills/user-acceptance (codex/ は同期) |
| writing-prose | 自作 | claude/skills/writing-prose (codex/ は同期) |
| writing-rspec | 自作 | claude/skills/writing-rspec (codex/ は同期) |
| herdr-core | 自作 | claude/skills/herdr-core (codex/ は同期) |
| hunk-review | 自作 | claude/skills/hunk-review (codex/ は同期) |
| nix-binary-cache | 自作 | claude/skills/nix-binary-cache (codex/ は同期) |
| improving-skills | 自作 | claude/skills/improving-skills (codex/ は同期) |
| agent-delegation | 自作 | claude/skills/agent-delegation (codex/ は同期) |
| browser-desktop-operation | 自作 | claude/skills/browser-desktop-operation (codex/ は同期) |

外部 skill は `agent-shared/bin/managed-skills.sh` で登録・同期する。
