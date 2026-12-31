"""Git for Windows の bash を選ぶ。"""

from functools import cache
import os
from pathlib import Path
import subprocess


@cache
def bash():
    if os.name != "nt":
        return "bash"
    # PowerShell やログオン時のタスクの PATH では、System32 の bash.exe (WSL) が Git Bash より先に見つかる。
    # usr/bin/bash.exe は PATH に基本コマンドを加えないため、bin の方を使う。
    # git var GIT_SHELL_PATH は PATH の順で答えが変わるため、Git の導入先は --exec-path から求める。
    # CREATE_NO_WINDOW がないと、pythonw.exe から呼ばれたときに毎回ウィンドウが開く。
    core = subprocess.check_output(["git", "--exec-path"], encoding="utf-8",
                                   creationflags=subprocess.CREATE_NO_WINDOW)
    root = Path(core.strip()).parents[2]
    # Scoop の更新後も保存済みのパスが使えるよう、同じ導入先を指すリンクを優先する。
    current = root.parent / "current"
    if current.is_dir() and current.samefile(root):
        root = current
    return root / "bin/bash.exe"
