import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

from memory_sync_config import BASH, BIN, FLAGS, WORK, SharedFolder, config, ssh_command
import personal_memory as memory
from personal_sync import inspect, merge, sync, unique_keys


def scan(data, files):
    inspect(files)
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        path = Path(tmp) / "current.json"
        path.write_bytes(data + b"\n" + "\n".join([*files, *files.values()]).encode())
        report = subprocess.run([BASH, (BIN / "scan-agent-secrets.sh").as_posix(),
                                 "--files-only", path.as_posix()], cwd=tmp,
                                stdin=subprocess.DEVNULL, capture_output=True, creationflags=FLAGS, check=True)
        output = report.stdout + report.stderr
        if (re.findall(rb"scanned ~([0-9]+) bytes", output) != [str(path.stat().st_size).encode()]
                or b"no leaks found" not in output or re.search(rb"\b(ERR|FTL)\b", output)):
            raise ValueError("個人記憶の秘密情報検査を完了できません。")


def send(stream, message, *, revision=None):
    data = json.dumps(message, ensure_ascii=False).encode()
    if "files" in message:
        scan(data, message["files"])
    if revision is not None:
        with memory.connect() as db:
            if memory.current(db) != revision:
                raise ValueError
    stream.write(data + b"\n")
    stream.flush()


def read(stream):
    return json.loads(stream.readline(), object_pairs_hook=unique_keys)


def save(db, revision, files):
    if memory.current(db) != revision:
        raise ValueError
    if files != memory.read(db, revision):
        inspect(files)
        return memory.append(db, uuid.uuid4().hex, files, "別の端末と個人記憶を同期")
    return revision


def verify_restore(db, previous, current, remote):
    if previous == current:
        return
    base = memory.tree(db, previous)
    local = memory.tree(db, current)
    changed = {p for p in base.keys() | remote.keys()
               if local.get(p) == base.get(p) and (memory.digest(remote[p]) if p in remote else None) != base.get(p)}
    if not changed:
        return
    for row, in db.execute("SELECT revision FROM revisions WHERE sequence > "
                           "(SELECT sequence FROM revisions WHERE revision=?) AND revision<>?", (previous, current)):
        tree = memory.tree(db, row)
        if any(tree.get(p) != base.get(p) for p in changed):
            raise ValueError


def serve():
    rx, tx = sys.stdin.buffer, sys.stdout.buffer
    request = read(rx)
    with memory.connect() as db:
        revision = memory.current(db)
        local = memory.read(db, revision)
    digest = memory.manifest(local)
    if request["id"] != sys.argv[2]:
        raise ValueError
    if request["digest"] == digest:
        send(tx, {"digest": digest, "revision": revision})
        return
    send(tx, {"files": local, "digest": digest}, revision=revision)
    proposal = read(rx)
    if proposal["expected"] != digest:
        raise ValueError
    merged = proposal.get("files", local)
    with memory.connect(write=True) as db:
        verify_restore(db, proposal["previous"], revision, merged)
        current = save(db, revision, merged)
    send(tx, {"digest": memory.manifest(merged), "revision": current})


def client(rx, tx):
    endpoint = config()
    peer = memory.manifest([endpoint["peer"], endpoint["id"]])
    checkpoint = WORK / "last-match.json"
    with memory.connect() as db:
        revision = memory.current(db)
        local = memory.read(db, revision)
        previous = None
        if checkpoint.exists():
            memory.private(checkpoint)
            saved = json.loads(checkpoint.read_bytes())
            if saved["peer"] != peer:
                raise ValueError
            previous = saved["revision"]
            base = memory.read(db, previous)
    digest = memory.manifest(local)
    send(tx, {"digest": digest, "id": endpoint["id"]})
    reply = read(rx)
    merged = local
    if reply["digest"] != digest:
        remote = reply["files"]
        inspect(remote)
        if memory.manifest(remote) != reply["digest"] or previous is None:
            raise ValueError
        merged, conflicts = merge(base, local, remote)
        if conflicts:
            raise ValueError
        with memory.connect() as db:
            verify_restore(db, previous, revision, remote)
        proposal = {"expected": reply["digest"], "previous": saved["remote"]}
        if merged != remote:
            proposal["files"] = merged
        send(tx, proposal, revision=revision)
        reply = read(rx)
        if reply["digest"] != memory.manifest(merged):
            raise ValueError
    with memory.connect(write=True) as db:
        current = save(db, revision, merged)
    if current != previous or reply["revision"] != saved["remote"]:
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            pending = Path(tmp) / checkpoint.name
            pending.write_text(json.dumps(dict(peer=peer, revision=current, remote=reply["revision"])), encoding="utf-8")
            pending.replace(checkpoint)


def main():
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        serve()
        return 0
    if "folder" in config():
        args = sys.argv[1:]
        show = args == ["--personal-conflicts"]
        resolve = len(args) == 2 and args[0] == "--resolve-personal"
        if args and not (show or resolve):
            return 1
        folder = SharedFolder()
        folder_id = folder.check()

        def before_publish(data, files):
            scan(data, files)
            folder.check()

        result = sync(folder.root, show, Path(args[1]) if resolve else None,
                      before_publish=before_publish, folder_id=folder_id)
        if args:
            print(json.dumps(result, ensure_ascii=True))
        return 0
    if len(sys.argv) != 1:
        return 1
    with subprocess.Popen(ssh_command("memory_sync_personal.py", "--serve"), cwd=WORK,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=FLAGS) as proc:
        try:
            client(proc.stdout, proc.stdin)
        finally:
            proc.stdin.close()
            proc.stdout.close()
    return int(proc.returncode != 0)


if __name__ == "__main__":
    try:
        status = main()
    except Exception as error:
        if len(sys.argv) > 1 and sys.argv[1] in ("--personal-conflicts", "--resolve-personal"):
            if type(error) is ValueError:
                print(str(error), file=sys.stderr)
            else:
                print("個人記憶を同期できません。接続、設定、秘密情報検査の環境を確認してください。", file=sys.stderr)
        status = 1
    if len(sys.argv) == 1:
        print(json.dumps({"status": "outdated" if status else "current"}))
    sys.exit(status)
