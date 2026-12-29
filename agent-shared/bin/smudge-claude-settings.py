#!/usr/bin/env python3
"""claude/settings.json の Git filter (smudge): 端末の控えから model の指定を戻す。

控えが無いマシンでは、追跡されていた版 (HEAD) の model を clean 経由で控えに取り込んでから戻す。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
STORE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "claude-settings" / "model.json"


def snapshot_model():
    if STORE.is_file():
        return json.loads(STORE.read_text(encoding="utf-8")).get("model")
    return None


def main():
    # Windows の標準入出力は文字コードと改行を変えることがあるため、バイト列のまま扱う。
    data = json.loads(sys.stdin.buffer.read())
    model = snapshot_model()
    if model is None:
        head = subprocess.run(
            ["git", "show", "HEAD:claude/settings.json"],
            cwd=REPO_ROOT, capture_output=True)
        if head.returncode == 0:
            clean = REPO_ROOT / "agent-shared/bin/clean-claude-settings.py"
            rendered = subprocess.run(
                [sys.executable, str(clean)], input=head.stdout,
                capture_output=True, cwd=REPO_ROOT)
            if rendered.returncode == 0:
                model = snapshot_model()
    if model is not None:
        data["model"] = model
    sys.stdout.buffer.write((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
