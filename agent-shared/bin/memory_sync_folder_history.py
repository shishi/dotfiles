import contextlib
from compression import zstd
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from memory_sync_config import private_directory
from personal_memory import private
from personal_sync import exchange_lock


PACKET_NAME = re.compile(r"([0-9]{16})-([0-9a-f]{64})\.zst")
PROJECT_NAME = re.compile(r"[0-9a-f]{64}")
BATCH_ROWS = 256
BATCH_BYTES = 8 * 1024 * 1024


def directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    private_directory(path)
    return path


def checksum(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def project_id(project):
    return sha256(project.encode()).hexdigest()


def batch_paths(path):
    packets = sorted(file for file in path.iterdir() if file.suffix.casefold() == ".zst")
    for index, packet in enumerate(packets, 1):
        matched = PACKET_NAME.fullmatch(packet.name)
        if matched is None or int(matched[1]) != index:
            raise ValueError
    return packets


def progress(db, identity, project):
    row = db.execute("SELECT packet FROM folder_history_progress WHERE folder=? AND project=?",
                     (identity, project)).fetchone()
    return row[0] if row else ""


def save_progress(db, identity, project, packet):
    db.execute("INSERT OR REPLACE INTO folder_history_progress VALUES (?, ?, ?)",
               (identity, project, packet.name))


def accepted(db, identity, event):
    return db.execute("""
        SELECT 1 FROM events e JOIN folder_history_events f ON f.sequence=e.sequence
        WHERE e.id=? AND f.folder=?
    """, (event, identity)).fetchone() is not None


def conflicting(db, identity, event):
    return db.execute("SELECT 1 FROM folder_history_conflicts WHERE folder=? AND event=?",
                      (identity, event)).fetchone() is not None


def remember_conflict(db, identity, project, event):
    db.execute("INSERT OR IGNORE INTO folder_history_conflicts VALUES (?, ?, ?)",
               (identity, project, event))


def receive(db, identity, project, path, folder, api):
    private(path)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        copy = Path(tmp) / path.name
        shutil.copyfile(path, copy)
        if checksum(copy) != PACKET_NAME.fullmatch(path.name)[2]:
            raise ValueError
        with zstd.open(copy, "rb") as data:
            received_project = json.loads(data.readline())["project"]
        if project_id(received_project) != project:
            raise ValueError

        added = 0
        with db:
            db.execute("BEGIN IMMEDIATE")
            for row in api["unpack"](copy, received_project):
                if not isinstance(row, dict) or row.get("project") != received_project:
                    raise ValueError
                api["check_content"](row)
                event = row["id"]
                existing = db.execute("SELECT project FROM events WHERE id=?", (event,)).fetchone()
                if existing:
                    old = next(api["store"].records(db, existing[0], ids=[event]))
                    if old != row:
                        remember_conflict(db, identity, project, event)
                        continue
                if any(conflicting(db, identity, parent) for parent in row["parents"]):
                    remember_conflict(db, identity, project, event)
                    continue
                if existing is None:
                    added += api["store"].put(db, row)
                db.execute("""
                    INSERT OR IGNORE INTO folder_history_events
                    SELECT ?, sequence FROM events WHERE id=?
                """, (identity, event))
            save_progress(db, identity, project, path)
        return received_project, added


def unshared_rows(db, identity, project, after, api):
    where = api["store"].project_filter((project,), db=db)
    sequences = dict(db.execute(f"""
        SELECT e.id, e.sequence FROM events e
        WHERE {where} AND e.sequence>? AND NOT EXISTS (
          SELECT 1 FROM folder_history_events f WHERE f.folder=? AND f.sequence=e.sequence
        ) AND NOT EXISTS (
          SELECT 1 FROM folder_history_conflicts f WHERE f.folder=? AND f.event=e.id
        )
        ORDER BY e.sequence LIMIT ?
    """, (project, after, identity, identity, BATCH_ROWS)))
    size = 0
    for row in api["store"].records(db, project, ids=list(sequences)):
        yield sequences[row["id"]], row
        size += len(api["encode"](row))
        if size >= BATCH_BYTES:
            return


def prepare_packet(db, identity, rows, api):
    pending = {}
    held = set()
    for row in rows:
        event = row["id"]
        key = sha256(event.encode()).hexdigest()
        if any(sha256(parent.encode()).hexdigest() not in pending
               and not accepted(db, identity, parent) for parent in row["parents"]):
            held.add(key)
            continue
        try:
            api["check_content"](row)
        except api["SensitiveRecord"]:
            held.add(key)
            continue
        pending[key] = row
    return pending, held


def publish(endpoint, path, payload, digest):
    endpoint.check()
    private_directory(path.parent)
    candidate = path.with_name(".pending")
    try:
        private(candidate)
    except FileNotFoundError:
        pass
    else:
        candidate.unlink()
    try:
        with candidate.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if checksum(candidate) != digest:
            raise ValueError
        endpoint.check()
        candidate.replace(path)
        if checksum(path) != digest:
            raise ValueError
    finally:
        candidate.unlink(missing_ok=True)


def sync_project(endpoint, identity, db, path, project, folder, api, checked_packet, report):
    packets = batch_paths(path)
    last = progress(db, identity, path.name)
    done = int(last.split("-", 1)[0]) if last else 0
    if done and (done > len(packets) or packets[done - 1].name != last):
        raise ValueError
    for packet in packets[done:]:
        endpoint.check()
        project, added = receive(db, identity, path.name, packet, folder, api)
        report["received"] += added

    if project is None:
        return
    number = len(packets)
    after = 0
    while batch := list(unshared_rows(db, identity, project, after, api)):
        after = batch[-1][0]
        pending, held = prepare_packet(db, identity, (row for _, row in batch), api)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            header, payload = checked_packet(db, project, Path(tmp), pending, held)
        report["held_send"] += len(header["held"])
        if header["state"] not in ("ok", "partial"):
            report["state"] = header["state"]
            return
        if payload:
            number += 1
            digest = header["sha256"]
            dest = path / f"{number:016d}-{digest}.zst"
            publish(endpoint, dest, payload, digest)
            sent = {row["id"] for row in pending.values()}
            with db:
                db.executemany("INSERT OR IGNORE INTO folder_history_events VALUES (?, ?)",
                               ((identity, sequence) for sequence, row in batch if row["id"] in sent))
                save_progress(db, identity, path.name, dest)
            report["sent"] += len(sent)
    report["held_receive"] = db.execute("""
        SELECT count(*) FROM folder_history_conflicts WHERE folder=? AND project=?
    """, (identity, path.name)).fetchone()[0]
    where = api["store"].project_filter((project,), db=db)
    divergent = db.execute(f"""
        SELECT 1 FROM decisions d JOIN events e USING(id)
        WHERE {where} AND NOT EXISTS (SELECT 1 FROM parents p WHERE p.parent=d.id)
        GROUP BY d.key HAVING count(*) > 1 LIMIT 1
    """, (project,)).fetchone()
    if report["held_receive"] or divergent:
        report["state"] = "conflict"
    elif report["held_send"]:
        report["state"] = "partial"


def sync_folder(endpoint, db_path, api, checked_packet, folder):
    marker = endpoint.check()
    history = directory(endpoint.root / "history")
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with contextlib.closing(api["store"].connect(db_path)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS folder_history_destinations (
                number INTEGER PRIMARY KEY NOT NULL, marker TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS folder_history_events (
                folder INTEGER NOT NULL REFERENCES folder_history_destinations(number), sequence INTEGER NOT NULL REFERENCES events(sequence),
                PRIMARY KEY (folder, sequence)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS folder_history_conflicts (
                folder INTEGER NOT NULL REFERENCES folder_history_destinations(number), project TEXT NOT NULL, event TEXT NOT NULL,
                PRIMARY KEY (folder, event)
            ) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS folder_history_progress (
                folder INTEGER NOT NULL REFERENCES folder_history_destinations(number), project TEXT NOT NULL, packet TEXT NOT NULL,
                PRIMARY KEY (folder, project)
            );
        """)
        with db:
            db.execute("INSERT OR IGNORE INTO folder_history_destinations(marker) VALUES (?)", (marker,))
            identity, = db.execute("SELECT number FROM folder_history_destinations WHERE marker=?",
                                   (marker,)).fetchone()
        own = {project_id(project): project for project, in db.execute("SELECT DISTINCT project FROM events")}
        remote = {path.name for path in history.iterdir() if PROJECT_NAME.fullmatch(path.name)}
        projects = sorted(own.keys() | remote)
        if not projects:
            print(json.dumps(dict(state="ok", sent=0, received=0)), flush=True)
        failed = False
        for index, project in enumerate(projects):
            report = dict(index=index, state="ok", sent=0, received=0, held_send=0, held_receive=0)
            try:
                endpoint.check()
                private_directory(history)
                path = directory(history / project)
                with exchange_lock(path / ".lock"):
                    sync_project(endpoint, identity, db, path, own.get(project), folder, api, checked_packet, report)
            except Exception:
                report["state"] = "folder"
            print(json.dumps(report), flush=True)
            failed |= report["state"] != "ok"
    return int(failed)
