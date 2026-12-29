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
    return Path(core.strip()).parents[2] / "bin/bash.exe"


def tool(name):
    """Git Bash の PATH にある基本コマンド。PowerShell から起動したときも見つける。"""
    return name if os.name != "nt" else bash().parents[1] / f"usr/bin/{name}.exe"
