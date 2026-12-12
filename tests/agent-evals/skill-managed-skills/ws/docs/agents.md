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
| adr | 自作 | agent-shared/skills/adr |
| code-comments | 自作 | agent-shared/skills/code-comments |
| create-rule | 自作 | agent-shared/skills/create-rule |
| git-commit | 自作 | agent-shared/skills/git-commit |
| git-lossless-integrate | 自作 | agent-shared/skills/git-lossless-integrate |
| investigation-discipline | 自作 | agent-shared/skills/investigation-discipline |
| logging | 自作 | agent-shared/skills/logging |
| missing-tools | 自作 | agent-shared/skills/missing-tools |
| precedent-research | 自作 | agent-shared/skills/precedent-research |
| relational-data-modeling | 自作 | agent-shared/skills/relational-data-modeling |
| review-gate | 自作 | agent-shared/skills/review-gate |
| grilling | mattpocock/skills の grill-me・grill-with-docs を取り込んで自作化 | agent-shared/skills/grilling |
| domain-modeling | mattpocock/skills の同名 skill を fork | agent-shared/skills/domain-modeling |
| brainstorming | obra/superpowers (managed-skills で自動取得) | 編集しない (fork で移す) |
| secrets-scan | 自作 | agent-shared/skills/secrets-scan |
| test-red-first | 自作 | agent-shared/skills/test-red-first |
| user-acceptance | 自作 | agent-shared/skills/user-acceptance |
| writing-prose | 自作 | agent-shared/skills/writing-prose |
| writing-rspec | 自作 | agent-shared/skills/writing-rspec |
| herdr-core | 自作 | agent-shared/skills/herdr-core |
| hunk-review | 自作 | agent-shared/skills/hunk-review |
| nix-binary-cache | 自作 | agent-shared/skills/nix-binary-cache |
| improving-skills | 自作 | agent-shared/skills/improving-skills |
| agent-delegation | 自作 | agent-shared/skills/agent-delegation |
| browser-desktop-operation | 自作 | agent-shared/skills/browser-desktop-operation |

外部 skill は `agent-shared/bin/managed-skills.sh` で登録・同期する。
