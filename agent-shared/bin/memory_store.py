from collections.abc import Iterator
from compression import zstd
from hashlib import sha256
from pathlib import Path
import re
import sqlite3


_APPLICATION_ID = 0x4D454D31
_VERSION = 2
_pattern = (Path(__file__).resolve().parents[1] / "hooks/lib/memory-secret-pattern.ere").read_text(encoding="utf-8").strip()
if not _pattern:
    raise SystemExit("秘密情報の検査設定が空です。")
SECRET = re.compile(_pattern.replace("[:alnum:]", "a-zA-Z0-9").replace("[:space:]", r"\s").encode(), re.I)
_SCHEMA = f"""
BEGIN IMMEDIATE;
CREATE TABLE IF NOT EXISTS bodies (
    number INTEGER PRIMARY KEY NOT NULL,
    digest BLOB NOT NULL UNIQUE,
    compressed BLOB NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS terms USING fts5(
    text, content='', tokenize='trigram case_sensitive 1', detail=none
);
CREATE TABLE IF NOT EXISTS events (
    sequence INTEGER PRIMARY KEY NOT NULL,
    id TEXT NOT NULL UNIQUE,
    project TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL,
    body INTEGER NOT NULL REFERENCES bodies(number)
);
CREATE INDEX IF NOT EXISTS by_project ON events(project);
CREATE INDEX IF NOT EXISTS by_body ON events(body, project);
CREATE TABLE IF NOT EXISTS event_times (
    id TEXT PRIMARY KEY NOT NULL REFERENCES events(id),
    time TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY NOT NULL REFERENCES events(id),
    key TEXT NOT NULL CHECK(key <> '')
);
CREATE INDEX IF NOT EXISTS by_key ON decisions(key);
CREATE TABLE IF NOT EXISTS parents (
    child TEXT NOT NULL REFERENCES decisions(id),
    parent TEXT NOT NULL REFERENCES decisions(id),
    position INTEGER NOT NULL,
    PRIMARY KEY (child, position),
    UNIQUE (parent, child),
    CHECK (child <> parent)
);
PRAGMA application_id = {_APPLICATION_ID};
PRAGMA user_version = {_VERSION};
COMMIT;
"""


class SensitiveRecord(ValueError):
    pass


def check_content(record):
    for value in record.values():
        for field in value if isinstance(value, list) else (value,):
            if not isinstance(field, str):
                raise ValueError("記録の形式が違います。")
            data = field.encode()
            if SECRET.search(data) or (b'\\"' in data and SECRET.search(re.sub(rb'\\+"', b'"', data))):
                raise SensitiveRecord("秘密情報の疑いがあります。入力を確認してください。")


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        app, version, pages = db.execute("""
            SELECT application_id, user_version, page_count
            FROM pragma_application_id, pragma_user_version, pragma_page_count
        """).fetchone()
        if (app, version, pages) == (0, 0, 0):
            db.executescript(_SCHEMA)
        elif app != _APPLICATION_ID or version not in (1, _VERSION):
            raise ValueError("記憶 DB の形式が異なります。パスとバージョンを確認してください。")
        if db.execute("PRAGMA journal_mode = WAL").fetchone() != ("wal",):
            raise ValueError("WAL モードを使用できません。ローカルの DB ファイルを指定してください。")
        return db
    except BaseException:
        db.close()
        raise


_SELECT = """
SELECT e.id, e.project, e.kind, e.source, t.time, d.key, b.compressed
FROM events e JOIN bodies b ON e.body = b.number
LEFT JOIN event_times t ON t.id = e.id
LEFT JOIN decisions d ON d.id = e.id
WHERE """
_NEWEST = " ORDER BY t.time DESC, e.id DESC"


def _rows(db, where, params):
    for event, project, kind, source, time, key, data in db.execute(_SELECT + where, params):
        parents = []
        if key:
            parents = [row[0] for row in db.execute(
                "SELECT parent FROM parents WHERE child = ? ORDER BY position", (event,)
            )]
        yield dict(id=event, project=project, kind=kind, source=source, time=time or "",
                   key=key or "", parents=parents, body=zstd.decompress(data).decode())


_EXCLUDED = ("tool", "unknown")
_KINDS = {"decision", "user", "assistant", "note", "memory", *_EXCLUDED}
_FIELDS = {"id", "project", "kind", "source", "time", "body", "key"}


def _validate(db, record):
    if (not isinstance(record, dict) or record.keys() != _FIELDS | {"parents"}
            or not all(isinstance(record[k], str) for k in _FIELDS)
            or record["kind"] not in _KINDS
            or not isinstance(record["parents"], list)
            or not all(isinstance(p, str) for p in record["parents"])):
        raise ValueError("記録の形式が異なります。項目と型を確認してください。")
    parents = record["parents"]
    key = record["key"]
    if ((record["kind"] == "decision") != bool(key) or (parents and not key)
            or len(set(parents)) != len(parents)):
        raise ValueError("決定の関連が不正です。キーと親の指定を確認してください。")
    for parent in parents:
        if not db.execute("""
            SELECT 1 FROM decisions JOIN events USING(id)
            WHERE id = ? AND project = ? AND key = ?
        """, (parent, record["project"], key)).fetchone():
            raise ValueError("対応する親がありません。同じプロジェクトとキーの決定を先に登録してください。")


def put(db: sqlite3.Connection, record: dict) -> bool:
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    _validate(db, record)
    event = record["id"]
    existing = next(_rows(db, "e.id = ?", (event,)), None)
    if existing:
        if existing != record:
            raise ValueError("同じ ID に異なる記録があります。取り込み元を確認してください。")
        return False

    raw = record["body"].encode()
    digest = sha256(raw).digest()
    found = db.execute("SELECT number, compressed FROM bodies WHERE digest = ?", (digest,)).fetchone()
    if found:
        number, data = found
        if zstd.decompress(data) != raw:
            raise ValueError("同じハッシュの本文が一致しません。DB の破損を確認してください。")
    else:
        number = db.execute("INSERT INTO bodies(digest, compressed) VALUES (?, ?)",
                            (digest, zstd.compress(raw))).lastrowid
    if record["kind"] not in _EXCLUDED and not db.execute(
        "SELECT 1 FROM terms WHERE rowid = ?", (number,)
    ).fetchone():
        text = record["body"].casefold().replace("\0", "\n")
        if db.execute("PRAGMA user_version").fetchone()[0] >= 2:
            text += "\n" + "\x01".join(text)
        db.execute("INSERT INTO terms(rowid, text) VALUES (?, ?)", (number, text))

    db.execute("INSERT INTO events(id, project, kind, source, body) VALUES (?, ?, ?, ?, ?)",
               (event, record["project"], record["kind"], record["source"], number))
    if record["time"]:
        db.execute("INSERT INTO event_times VALUES (?, ?)", (event, record["time"]))
    if record["key"]:
        db.execute("INSERT INTO decisions VALUES (?, ?)", (event, record["key"]))
        db.executemany("INSERT INTO parents VALUES (?, ?, ?)",
                       ((event, parent, i) for i, parent in enumerate(record["parents"])))
    return True


def project_filter(projects):
    return "e.project IN (" + ",".join("?" for _ in projects) + ")"


def records(db: sqlite3.Connection, project: str, *, aliases=()) -> Iterator[dict]:
    projects = (project, *aliases)
    return _rows(db, project_filter(projects) + " ORDER BY e.sequence", projects)


def heads(db: sqlite3.Connection, project: str, key: str) -> list[dict]:
    return list(_rows(db, """
        e.project = ? AND d.key = ?
        AND NOT EXISTS (SELECT 1 FROM parents WHERE parent = e.id)
    """ + _NEWEST, (project, key)))


def material_source(label):
    return "material/" + sha256(label.encode()).hexdigest()


def material_key(record):
    source = record["source"]
    name = source if source.startswith("material/") else material_source(source)
    return record["project"], record["kind"], name


def search(db: sqlite3.Connection, project: str, query: str, limit: int, *, prefer_notes=False, aliases=()) -> list[dict]:
    if limit <= 0:
        return []
    needle = query.casefold()
    projects = (project, *aliases)
    where = project_filter(projects) + " AND e.kind NOT IN (?, ?)"
    params = [*projects, *_EXCLUDED]
    token = needle[:3]
    if len(needle) == 2 and db.execute("PRAGMA user_version").fetchone()[0] >= 2:
        token = "\x01".join(needle)
    index = ""
    if len(token) == 3 and "\0" not in token:
        index = "INDEXED BY by_body"
        where += " AND e.body IN (SELECT rowid FROM terms WHERE terms MATCH ?)"
        params.append('"' + token.replace('"', '""') + '"')
    matches = []
    order = " ORDER BY " + ("(e.kind = 'note') DESC, " if prefer_notes else "")
    order += "t.time DESC, e.sequence DESC"
    extra_notes = {}
    material_names = {}
    candidates = f"""SELECT e.sequence, e.body FROM events e {index}
                     LEFT JOIN event_times t ON t.id=e.id WHERE {where}{order}"""
    for sequence, body in db.execute(candidates, params):
        record = next(_rows(db, "e.sequence = ?", (sequence,)))
        if needle not in record["body"].casefold():
            continue
        if record["kind"] in ("note", "tool"):
            key = material_key(record)
            if material_names.setdefault((key, body), record["source"]) != record["source"]:
                continue
            if prefer_notes and record["kind"] == "note" and matches:
                if key != material_key(matches[0]) and len(extra_notes) < limit - 1:
                    extra_notes.setdefault(key, record)
                continue
        matches.append(record)
        if len(matches) == limit:
            break
    return (matches + list(extra_notes.values()))[:limit]
