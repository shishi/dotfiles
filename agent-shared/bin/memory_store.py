from collections.abc import Iterator
from compression import zstd
from hashlib import sha256
from itertools import pairwise
import json
from pathlib import Path
import re
import sqlite3
import struct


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
        elif app != _APPLICATION_ID or version not in (1, _VERSION, 3):
            raise ValueError("記憶 DB の形式が異なります。パスとバージョンを確認してください。")
        if db.execute("PRAGMA journal_mode = WAL").fetchone() != ("wal",):
            raise ValueError("WAL モードを使用できません。ローカルの DB ファイルを指定してください。")
        return db
    except BaseException:
        db.close()
        raise


def enable_compact(db):
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return
    db.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS event_clock (
            sequence INTEGER PRIMARY KEY NOT NULL REFERENCES events(sequence),
            time TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bigram_masks (
            mask INTEGER PRIMARY KEY NOT NULL,
            b0 INTEGER NOT NULL, b1 INTEGER NOT NULL, b2 INTEGER NOT NULL, b3 INTEGER NOT NULL,
            b4 INTEGER NOT NULL, b5 INTEGER NOT NULL, b6 INTEGER NOT NULL, b7 INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bigrams (
            mask INTEGER NOT NULL REFERENCES bigram_masks(mask),
            number INTEGER NOT NULL REFERENCES bodies(number),
            PRIMARY KEY(mask, number)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS dictionaries (
            number INTEGER PRIMARY KEY NOT NULL REFERENCES bodies(number),
            project TEXT NOT NULL,
            kind TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS by_dictionary ON dictionaries(project,kind);
        CREATE TABLE IF NOT EXISTS dictionary_uses (
            number INTEGER PRIMARY KEY NOT NULL REFERENCES bodies(number),
            dictionary INTEGER NOT NULL REFERENCES dictionaries(number),
            CHECK(dictionary < number)
        );
        CREATE INDEX IF NOT EXISTS by_review ON events(source)
            WHERE kind='unknown' AND source GLOB 'guardian_review/codex/*';
        PRAGMA user_version = 3;
        COMMIT;
    """)


def compact(db):
    return db.execute("PRAGMA user_version").fetchone()[0] == 3


def dictionary(db, number):
    data, = db.execute("SELECT compressed FROM bodies WHERE number=?", (number,)).fetchone()
    return zstd.ZstdDict(zstd.decompress(data), is_raw=True)


def save_body(db, digest, raw, record):
    data = zstd.compress(raw, level=12)
    shared = None
    eligible = 16384 <= len(raw) <= 1048576 and record["kind"] not in _EXCLUDED and compact(db)
    if eligible:
        base = db.execute("""
            SELECT number FROM dictionaries WHERE project=? AND kind=? ORDER BY number DESC LIMIT 1
        """, (record["project"], record["kind"])).fetchone()
        if base:
            delta = zstd.compress(raw, options={zstd.CompressionParameter.compression_level: 12,
                                                zstd.CompressionParameter.checksum_flag: 1},
                                  zstd_dict=dictionary(db, base[0]))
            if len(delta) < len(data) // 2:
                data, shared = delta, base[0]
    number = db.execute("INSERT INTO bodies(digest,compressed) VALUES (?,?)", (digest, data)).lastrowid
    if shared:
        db.execute("INSERT INTO dictionary_uses VALUES (?,?)", (number, shared))
    elif eligible:
        db.execute("INSERT INTO dictionaries VALUES (?,?,?)", (number, record["project"], record["kind"]))
    return number


def unpack_body(db, data, base):
    return zstd.decompress(data, zstd_dict=dictionary(db, base)) if base else zstd.decompress(data)


_SELECT = """
SELECT e.id, e.project, e.kind, e.source, {time} AS recorded_at, d.key, b.compressed, {base}
FROM events e JOIN bodies b ON e.body = b.number
LEFT JOIN event_times t ON t.id = e.id
{joins}
LEFT JOIN decisions d ON d.id = e.id
WHERE """
_CLOCK = "LEFT JOIN event_clock c ON c.sequence=e.sequence"
_TIME = "coalesce(c.time,t.time)"


def _rows(db, where, params):
    if compact(db):
        query = _SELECT.format(time=_TIME, base="u.dictionary",
                               joins=_CLOCK + " LEFT JOIN dictionary_uses u ON u.number=e.body")
    else:
        query = _SELECT.format(time="t.time", base="NULL", joins="")
    for event, project, kind, source, time, key, data, base in db.execute(query + where, params):
        parents = []
        if key:
            parents = [row[0] for row in db.execute(
                "SELECT parent FROM parents WHERE child = ? ORDER BY position", (event,)
            )]
        yield dict(id=event, project=project, kind=kind, source=source, time=time or "",
                   key=key or "", parents=parents, body=unpack_body(db, data, base).decode())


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


INDEX_BLOCK = 768
QUERY_PREFIX = 16


def bigram_masks(text):
    masks = [0] * 8
    for left, right in pairwise(map(ord, text)):
        word, bit = divmod((left * 131 + right) % (63 * len(masks)), 63)
        masks[word] |= 1 << bit
    return masks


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
        base = compact(db) and db.execute(
            "SELECT dictionary FROM dictionary_uses WHERE number=?", (number,)).fetchone()
        if unpack_body(db, data, base and base[0]) != raw:
            raise ValueError("同じハッシュの本文が一致しません。DB の破損を確認してください。")
    else:
        number = save_body(db, digest, raw, record)
    if record["kind"] not in _EXCLUDED:
        blocks = compact(db)
        lookup = ("SELECT 1 FROM events WHERE body=? AND kind NOT IN ('tool', 'unknown')" if blocks
                  else "SELECT 1 FROM terms WHERE rowid=?")
        if not found or not db.execute(lookup, (number,)).fetchone():
            text = record["body"].casefold().replace("\0", "\n")
            if blocks:
                for start in range(0, len(text), INDEX_BLOCK):
                    block = text[start:start + INDEX_BLOCK + QUERY_PREFIX - 1]
                    masks = bigram_masks(block)
                    key = int.from_bytes(sha256(struct.pack("<8Q", *masks)).digest()[:8], signed=True)
                    db.execute("""
                        INSERT INTO bigram_masks VALUES (?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(mask) DO UPDATE SET
                            b0=b0|excluded.b0, b1=b1|excluded.b1, b2=b2|excluded.b2, b3=b3|excluded.b3,
                            b4=b4|excluded.b4, b5=b5|excluded.b5, b6=b6|excluded.b6, b7=b7|excluded.b7
                    """, (key, *masks))
                    db.execute("INSERT OR IGNORE INTO bigrams VALUES (?,?)", (key, number))
            else:
                if db.execute("PRAGMA user_version").fetchone()[0] >= 2:
                    text += "\n" + "\x01".join(text)
                db.execute("INSERT INTO terms(rowid, text) VALUES (?, ?)", (number, text))

    sequence = db.execute("INSERT INTO events(id, project, kind, source, body) VALUES (?, ?, ?, ?, ?)",
                          (event, record["project"], record["kind"], record["source"], number)).lastrowid
    if record["time"]:
        if compact(db):
            db.execute("INSERT INTO event_clock VALUES (?, ?)", (sequence, record["time"]))
        else:
            db.execute("INSERT INTO event_times VALUES (?, ?)", (event, record["time"]))
    if record["key"]:
        db.execute("INSERT INTO decisions VALUES (?, ?)", (event, record["key"]))
        db.executemany("INSERT INTO parents VALUES (?, ?, ?)",
                       ((event, parent, i) for i, parent in enumerate(record["parents"])))
    return True


def project_filter(projects):
    return "e.project IN (" + ",".join("?" for _ in projects) + ")"


def records(db: sqlite3.Connection, project: str, *, aliases=(), ids=None) -> Iterator[dict]:
    projects = (project, *aliases)
    where = project_filter(projects)
    if ids is not None:
        # ID を指定した同期でプロジェクト全件の索引走査を繰り返さない。
        where = "+" + where + " AND e.id IN (SELECT value FROM json_each(?))"
        projects += (json.dumps(list(ids)),)
    return _rows(db, where + " ORDER BY e.sequence", projects)


def heads(db: sqlite3.Connection, project: str, key: str) -> list[dict]:
    return list(_rows(db, """
        e.project = ? AND d.key = ?
        AND NOT EXISTS (SELECT 1 FROM parents WHERE parent = e.id)
        ORDER BY recorded_at DESC, e.id DESC
    """, (project, key)))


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
    where += """ AND (e.kind NOT IN ('user','assistant') OR
        'guardian_review/' || substr(e.source,1,instr(e.source,':')-1) NOT IN (
            SELECT source FROM events WHERE kind='unknown' AND source GLOB 'guardian_review/codex/*'
        ))"""
    params = [*projects, *_EXCLUDED]
    legacy_token = needle[:3]
    if len(needle) == 2 and db.execute("PRAGMA user_version").fetchone()[0] >= 2:
        legacy_token = "\x01".join(needle)
    index = ""
    if len(legacy_token) == 3 and "\0" not in legacy_token:
        index = "INDEXED BY by_body"
        indexed = "SELECT rowid FROM terms WHERE terms MATCH ?"
        params.append('"' + legacy_token.replace('"', '""') + '"')
        if compact(db):
            masks = bigram_masks(needle[:QUERY_PREFIX].replace("\0", "\n"))
            indexed += " UNION ALL SELECT number FROM bigrams WHERE mask IN (SELECT mask FROM bigram_masks WHERE "
            indexed += " AND ".join(f"(b{i} & ?) = ?" for i, mask in enumerate(masks) if mask) + ")"
            for mask in masks:
                if mask:
                    params.extend((mask, mask))
        where += f" AND e.body IN ({indexed})"
    matches = []
    order = " ORDER BY " + ("(e.kind = 'note') DESC, " if prefer_notes else "")
    clock, timestamp = (_CLOCK, _TIME) if compact(db) else ("", "t.time")
    order += timestamp + " DESC, e.sequence DESC"
    extra_notes = {}
    material_names = {}
    candidates = f"""SELECT e.sequence, e.body FROM events e {index}
                     LEFT JOIN event_times t ON t.id=e.id {clock} WHERE {where}{order}"""
    excluded_bodies = set()
    for sequence, body in db.execute(candidates, params):
        if body in excluded_bodies:
            continue
        record = next(_rows(db, "e.sequence = ?", (sequence,)))
        if needle not in record["body"].casefold():
            excluded_bodies.add(body)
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
