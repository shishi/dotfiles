from functools import cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid


BIN = Path(__file__).resolve().parent
sys.path.insert(0, str(BIN.parent / "hooks/lib"))
from git_bash import bash
from personal_memory import STATE, private
from personal_sync import exchange_lock

BASH = bash()
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORK = Path.home() / ".local/state/agent-memory/sync"
WORK.mkdir(mode=0o700, exist_ok=True)


@cache
def config():
    values = json.loads((Path.home() / ".config/agent-memory/sync.json").read_bytes())
    if not isinstance(values, dict) or ("peer" in values) == ("folder" in values):
        raise ValueError("同期先には peer または folder のどちらかを設定してください。")
    return values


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


def private_directory(path):
    private(path, directory=True)
    if path.is_junction():
        raise ValueError("交換フォルダーの実体を指定してください。")


def read_identity(path):
    private(path)
    value = path.read_text(encoding="ascii")
    if not re.fullmatch(r"[0-9a-f]{32}\n", value):
        raise ValueError("共有フォルダーの識別子が不正です。")
    return value.rstrip("\n")


class SharedFolder:
    def __init__(self):
        client_id()
        self.root = Path(config()["folder"])
        if not self.root.is_absolute():
            raise ValueError("共有フォルダーを絶対パスで指定してください。")
        root = self.root.resolve()
        history = Path(os.getenv("AGENT_HISTORY_DB") or STATE / "history.sqlite3").resolve()
        if STATE.resolve().is_relative_to(root) or history.is_relative_to(root):
            raise ValueError("個人記憶と作業履歴の DB は共有フォルダーの外に置いてください。")
        self.marker = self.root / ".memory-sync-v1"
        endpoint = sha256(os.fsencode(self.root)).hexdigest()
        self.binding = WORK / f"folder-{endpoint}.id"

    def prepare(self, expected=None):
        private_directory(self.root)
        if expected is not None and read_identity(self.marker) != expected:
            raise ValueError("指定された共有フォルダーの識別子と一致しません。")
        try:
            read_identity(self.binding)
        except FileNotFoundError:
            pass
        else:
            return self.check()
        with exchange_lock(self.root / ".memory-sync.lock"):
            private_directory(self.root)
            try:
                identity = read_identity(self.marker)
            except FileNotFoundError:
                if expected is not None:
                    raise
                identity = uuid.uuid4().hex
                write_identity(self.marker, identity)
            if expected is not None and identity != expected:
                raise ValueError("指定された共有フォルダーの識別子と一致しません。")
            write_identity(self.binding, identity)
        return self.check()

    def check(self):
        private_directory(self.root)
        local = read_identity(self.binding)
        if read_identity(self.marker) != local:
            raise ValueError("登録した共有フォルダーの識別子と一致しません。")
        return local


def write_identity(path, value):
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".memory-sync-") as tmp:
        candidate = Path(tmp) / "identity"
        candidate.write_text(value + "\n", encoding="ascii", newline="\n")
        candidate.replace(path)
