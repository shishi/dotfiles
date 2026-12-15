#!/usr/bin/env python3
"""claude/settings.json の directory marketplace の絶対パスを相対パスへ寄せる。

`claude plugin marketplace add` は絶対パスを settings へ書くため、登録脚本の最後で本脚本を呼び、
設定ファイルの実パスからの相対表記へ直す。相対表記はリポジトリの配置場所によらず効き、
コミットしても可搬性を守れる (検査は check-dotfiles-portability.py が行う)。
"""

import json
import os
import re
import sys
from pathlib import Path


def is_absolute(path):
    return Path(path).is_absolute() or bool(re.match(r"^[A-Za-z]:[\\/]", path))


def main():
    config_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    settings = config_dir / "settings.json"
    if not settings.is_file():
        return 0
    data = json.loads(settings.read_text(encoding="utf-8"))
    base = settings.resolve().parent
    changed = False
    for entry in (data.get("extraKnownMarketplaces") or {}).values():
        source = entry.get("source") or {}
        if source.get("source") != "directory":
            continue
        path = source.get("path") or ""
        if path and is_absolute(path):
            source["path"] = Path(os.path.relpath(os.path.realpath(path), base)).as_posix()
            changed = True
    if changed:
        settings.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
