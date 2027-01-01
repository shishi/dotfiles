#!/usr/bin/env python3
"""claude/settings.json の Git filter (clean): model の指定を端末の控えへ移し、
directory marketplace の絶対パスを相対パスへ寄せてから出力する。

モデルの選択は端末ごとの状態なので追跡しない。控えは
~/.local/state/claude-settings/model.json に置き、smudge が checkout 時に戻す。
稼働中の checkout (設定ディレクトリがこのリポジトリの claude/ を指すとき) だけが控えを更新する。
"""

import json
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
STORE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "claude-settings" / "model.json"


def is_absolute(path):
    return Path(path).is_absolute() or bool(re.match(r"^[A-Za-z]:[\\/]", path))


def main():
    # Windows の標準入出力は文字コードと改行を変えることがあるため、バイト列のまま扱う。
    data = json.loads(sys.stdin.buffer.read())
    config_dir = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    live = (config_dir / "settings.json").resolve() == (REPO_ROOT / "claude" / "settings.json").resolve()
    if live:
        if "model" in data:
            STORE.parent.mkdir(parents=True, exist_ok=True)
            STORE.write_text(json.dumps({"model": data["model"]}, ensure_ascii=False) + "\n", encoding="utf-8")
        elif STORE.exists():
            STORE.unlink()
    data.pop("model", None)
    if "env" in data:
        data["env"].pop("CLAUDE_CODE_GIT_BASH_PATH", None)
    base = (REPO_ROOT / "claude").resolve()
    for entry in (data.get("extraKnownMarketplaces") or {}).values():
        source = entry.get("source") or {}
        if source.get("source") == "directory" and is_absolute(source.get("path") or ""):
            source["path"] = Path(os.path.relpath(os.path.realpath(source["path"]), base)).as_posix()
    sys.stdout.buffer.write((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
