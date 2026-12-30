import contextlib
from compression import zstd
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
import sys
import tempfile

from memory_sync_config import BASH, BIN, FLAGS, WORK, SharedFolder, config, ssh_command

DB = Path(os.getenv("AGENT_HISTORY_DB") or Path.home() / ".local/state/agent-memory/history.sqlite3").resolve()


def inventory(db, project):
    return {sha256(row["id"].encode()).hexdigest(): sha256(api["encode"](row)).hexdigest()
            for row in api["store"].records(db, project)}


def check_size(result, size):
    output = result.stdout + result.stderr
    counts = re.findall(rb"scanned ~([0-9]+) bytes", output)
    if not size or counts != [str(size).encode()] or re.search(rb"\b(ERR|FTL)\b", result.stderr):
        raise ValueError


def scan(packet, folder):
    with zstd.open(packet, "rb") as stream:
        plain = stream.read()
    path = folder / "history.json"
    lines = plain.rstrip(b"\n").split(b"\n")
    owners = [None] * (len(lines) + 1)
    with path.open("wb") as out:
        out.write(plain)
        for number, line in enumerate(lines, 1):
            row = json.loads(line)
            key = sha256(row["id"].encode()).hexdigest() if "id" in row else None
            owners[number] = key
            for value in row.values():
                for field in value if isinstance(value, list) else [value]:
                    if isinstance(field, str):
                        data = field.replace("\0", "\n").encode() + b"\n"
                        out.write(data)
                        owners.extend([key] * data.count(b"\n"))
    size = path.stat().st_size
    options = dict(cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, creationflags=FLAGS)
    result = subprocess.run([BASH, (BIN / "scan-agent-secrets.sh").as_posix(),
                             "--files-only", path.as_posix()], **options)
    check_size(result, size)
    if result.returncode == 0:
        if b"no leaks found" not in result.stderr:
            raise ValueError
        return set()
    if result.returncode != 1 or not re.search(rb"leaks found: [1-9]", result.stderr):
        raise ValueError
    report = subprocess.run(["gitleaks", "detect", "--no-git", "--redact", "--no-banner",
                             "--source", path, "--gitleaks-ignore-path", folder,
                             "--report-format", "json", "--report-path", "-", "--exit-code", "17"],
                            **options)
    check_size(report, size)
    if report.returncode != 17:
        raise ValueError
    held = set()
    for hit in json.loads(report.stdout):
        first, last = hit["StartLine"], hit["EndLine"]
        if not 1 <= first <= last < len(owners):
            raise ValueError
        held.update(owners[first:last + 1])
    if not held or None in held:
        raise ValueError
    return held


def outgoing(db, project, folder, own, other):
    conflicts = {key for key in own.keys() & other.keys() if own[key] != other[key]}
    missing = own.keys() - other.keys()
    if not missing:
        return {"state": "ok"}, b""
    held = set()
    stage = "export"
    try:
        pending = {}
        for row in api["store"].records(db, project):
            key = sha256(row["id"].encode()).hexdigest()
            if any(sha256(parent.encode()).hexdigest() in conflicts for parent in row["parents"]):
                conflicts.add(key)
            if key not in missing:
                continue
            if key in conflicts:
                held.add(key)
            try:
                api["check_content"](row)
            except api["SensitiveRecord"]:
                held.add(key)
            pending[key] = row
        if pending.keys() != missing:
            raise ValueError
        return checked_packet(db, project, folder, pending, held)
    except Exception:
        return {"state": stage, "held": sorted(held)}, b""


def checked_packet(db, project, folder, pending, held):
    stage = "export"
    try:
        while pending:
            stage = "export"
            for key, row in pending.items():
                if any(sha256(parent.encode()).hexdigest() in held for parent in row["parents"]):
                    held.add(key)
            for key in held:
                pending.pop(key, None)
            if not pending:
                break
            batch = folder / str(len(held))
            batch.mkdir()
            path = batch / "out.zst"
            if api["export"](db, project, path, pending.values())["exported"] != len(pending):
                raise ValueError
            payload = path.read_bytes()
            stage = "scan"
            detected = scan(path, batch)
            if path.read_bytes() != payload or not detected <= pending.keys():
                raise ValueError
            if not detected:
                return {"state": "partial" if held else "ok", "held": sorted(held),
                        "sha256": sha256(payload).hexdigest()}, payload
            held.update(detected)
        return {"state": "partial", "held": sorted(held)}, b""
    except Exception:
        return {"state": stage, "held": sorted(held)}, b""


def apply(project_id, project, folder, own, other, message, payload):
    stage = "verify"
    added = 0
    try:
        if message["state"] not in ("ok", "partial"):
            return {"state": "blocked", "added": 0}
        held = set(message.get("held", []))
        if not held <= other.keys() - own.keys() or bool(held) != (message["state"] == "partial"):
            raise ValueError
        other = {key: value for key, value in other.items() if key not in held}
        if other.keys() - own.keys():
            if not payload or sha256(payload).hexdigest() != message["sha256"]:
                raise ValueError
            path = folder / "in.zst"
            path.write_bytes(payload)
            if sha256(path.read_bytes()).hexdigest() != message["sha256"]:
                raise ValueError
            if project is None:
                with zstd.open(path, "rb") as stream:
                    project = json.loads(stream.readline())["project"]
                if sha256(project.encode()).hexdigest() != project_id:
                    raise ValueError
            stage = "merge"
            if not DB.is_file():
                raise ValueError
            with contextlib.closing(api["store"].connect(DB)) as db:
                added = api["save"](db, project, api["unpack"](path, project))["added"]
        elif payload:
            raise ValueError
        elif project is None:
            return {"state": "ok", "added": 0}
        stage = "readback"
        with contextlib.closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
            actual = inventory(db, project)
            if not (other | own).items() <= actual.items():
                raise ValueError
            if any(own[key] != other[key] for key in own.keys() & other.keys()):
                return {"state": "conflict", "added": added}
            where = api["store"].project_filter((project,), db=db)
            keys = db.execute(f"SELECT DISTINCT key FROM decisions JOIN events e USING(id) WHERE {where}", (project,))
            for key, in keys:
                if len(api["store"].heads(db, project, key)) != 1:
                    stage = "conflict"
                    raise ValueError
        return {"state": "ok", "added": added}
    except Exception:
        return {"state": stage, "added": added}


def receive(stream):
    message = json.loads(stream.readline())
    size = message.pop("size")
    if type(size) is not int or size < 0:
        raise ValueError
    payload = stream.read(size)
    if len(payload) != size:
        raise EOFError
    return message, payload


def exchange(peer, reader, writer, message, payload=b""):
    if not peer:
        reply = receive(reader)
    writer.write(json.dumps(dict(message, size=len(payload))).encode() + b"\n")
    writer.write(payload)
    writer.flush()
    return receive(reader) if peer else reply


def sync(peer, reader, writer, tmp):
    hello = {"version": 5}
    if exchange(peer, reader, writer, hello) != (hello, b""):
        raise ValueError
    if not DB.is_file():
        raise ValueError
    failed = False
    with contextlib.closing(api["store"].connect(DB)) as db:
        # 収集を止めず、照合から書き出しまで同じ版を読む。
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows = db.execute("SELECT DISTINCT project FROM events")
        own_ids = {sha256(name.encode()).hexdigest(): name for name, in rows}
        metadata = {"projects": sorted(own_ids)}
        manifest, body = exchange(peer, reader, writer, metadata)
        other_ids = manifest["projects"]
        if body or not isinstance(other_ids, list) or any(
                not isinstance(name, str) or not re.fullmatch("[0-9a-f]{64}", name)
                for name in other_ids):
            raise ValueError
        projects = sorted(own_ids.keys() | set(other_ids))
        if not projects and not peer:
            print(json.dumps(dict(state="ok", sent=0, received=0)), flush=True)
        for index, project_id in enumerate(projects):
            project = own_ids.get(project_id)
            folder = tmp / str(index)
            folder.mkdir()
            try:
                own = inventory(db, project) if project is not None else {}
            except Exception:
                own = None
            header, body = exchange(peer, reader, writer, {"project": project_id, "rows": own})
            if body or header["project"] != project_id:
                raise ValueError
            other = header["rows"]
            if own is None or other is None:
                failed = True
                if not peer:
                    print(json.dumps(dict(index=index, state="inventory", sent=0, received=0)), flush=True)
                continue
            packet = outgoing(db, project, folder, own, other) if own else ({"state": "ok"}, b"")
            incoming = exchange(peer, reader, writer, *packet)
            local = apply(project_id, project, folder, own, other, *incoming)
            remote, _ = exchange(peer, reader, writer, local)
            states = [part["state"] for part in (packet[0], incoming[0], local, remote)]
            if any(state not in ("ok", "partial", "scan", "export", "conflict", "blocked", "merge",
                                 "verify", "readback") for state in states):
                raise ValueError
            if any(type(count) is not int or count < 0 for count in (local["added"], remote["added"])):
                raise ValueError
            failed |= any(state != "ok" for state in states)
            if not peer:
                print(json.dumps(dict(index=index, send=states[0], receive=states[1],
                                      local=states[2], remote=states[3], sent=remote["added"],
                                      received=local["added"], held_send=len(packet[0].get("held", [])),
                                      held_receive=len(incoming[0].get("held", [])))), flush=True)
    return int(failed)


def main():
    global api
    os.umask(0o077)
    peer = sys.argv[1:] == ["--peer"]
    stage = "startup"
    try:
        if not peer and len(sys.argv) != 1:
            raise ValueError
        sys.path.insert(0, str(BIN))
        api = runpy.run_path(str(BIN / "memory-sqlite"))
        with tempfile.TemporaryDirectory(dir=WORK, prefix="history-") as tmp:
            if peer:
                return sync(True, sys.stdin.buffer, sys.stdout.buffer, Path(tmp))
            if "folder" in config():
                from memory_sync_folder_history import sync_folder
                stage = "folder"
                return sync_folder(SharedFolder(), DB, api, checked_packet, Path(tmp))
            stage = "transport"
            with subprocess.Popen(ssh_command("memory_sync_history.py", "--peer"), cwd=WORK,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, creationflags=FLAGS) as proc:
                try:
                    result = sync(False, proc.stdout, proc.stdin, Path(tmp))
                finally:
                    proc.stdin.close()
                    proc.stdout.close()
            return int(result or proc.returncode != 0)
    except Exception:
        if not peer:
            print(json.dumps({"state": stage}), flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
