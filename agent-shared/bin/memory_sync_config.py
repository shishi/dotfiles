from functools import cache
import json
import os
from pathlib import Path
import re
import subprocess
import sys


BIN = Path(__file__).resolve().parent
sys.path.insert(0, str(BIN.parent / "hooks/lib"))
from git_bash import bash

BASH = bash()
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORK = Path.home() / ".local/state/agent-memory/sync"
WORK.mkdir(mode=0o700, exist_ok=True)


@cache
def config():
    return json.loads((Path.home() / ".config/agent-memory/sync.json").read_bytes())


def client_id():
    value = config()["id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", value) or value == "server":
        raise ValueError("同期元の識別子が不正です。")
    return value


def ssh_command(script, mode):
    peer = config()["peer"]
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*", peer):
        raise ValueError("同期先の SSH ホスト名が不正です。")
    ssh = Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe" if os.name == "nt" else "ssh"
    return [ssh, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=3",
            peer, "python3", f"~/.agent-shared/bin/{script}", mode, *([client_id()] if mode == "--serve" else [])]
