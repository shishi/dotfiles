# agent-config

チームで共有している Claude Code の設定です。`install.sh` が `claude/` の中身を各自の `~/.claude/` へリンクします。

- `claude/CLAUDE.md`: 全員に共通の指示
- `claude/settings.json`: 権限と hook
- `claude/hooks/`: hook のスクリプト
- `agent-shared/skills/`: 共有の skill
- `tests/`: hook のテスト (`bash tests/run.sh`)
