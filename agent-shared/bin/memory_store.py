from collections.abc import Iterator
from compression import zstd
from contextlib import contextmanager
from functools import lru_cache, partial
from hashlib import sha256
from itertools import pairwise
import json
from pathlib import Path
import re
import sqlite3
import struct


_APPLICATION_ID = 0x4D454D31
_INDEXED_ID = 0x4D454D32
_VERSION = 2
_pattern = (Path(__file__).resolve().parents[1] / "hooks/lib/memory-secret-pattern.ere").read_text(encoding="utf-8").strip()
if not _pattern:
    raise SystemExit("秘密情報の検査設定が空です。")
SECRET = re.compile(_pattern.replace("[:alnum:]", "a-zA-Z0-9").replace("[:space:]", r"\s").encode(), re.I)
_SCHEMA = f"""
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
"""


_INDEX_SCHEMA = """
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
CREATE TABLE IF NOT EXISTS search_ranges (
    id INTEGER PRIMARY KEY NOT NULL,
    first INTEGER NOT NULL REFERENCES events(sequence),
    last INTEGER NOT NULL REFERENCES events(sequence),
    project TEXT NOT NULL,
    category INTEGER NOT NULL,
    newest TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS range_terms USING fts5(
    text, content='', tokenize='trigram case_sensitive 1', detail=none, columnsize=0
);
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


def supported(app, version):
    return (app == _APPLICATION_ID and version in (1, _VERSION, 3)) or (app, version) == (_INDEXED_ID, 3)


def _header(db):
    return db.execute("""
        SELECT application_id, user_version, page_count
        FROM pragma_application_id, pragma_user_version, pragma_page_count
    """).fetchone()


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        app, version, pages = _header(db)
        new = (app, version, pages) == (0, 0, 0)
        if new:
            # executescript の暗黙のコミットで、再確認と作成の間にロックを離さない。
            db.autocommit = True
            db.execute("BEGIN IMMEDIATE")
            app, version, pages = _header(db)
            new = app == version == 0 and pages <= 1 and not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
            if new:
                db.executescript(_SCHEMA + _INDEX_SCHEMA)
                _activate_index(db)
            db.execute("COMMIT")
            db.autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL
        if not new and not supported(app, version):
            raise ValueError("記憶 DB の形式が異なります。パスとバージョンを確認してください。")
        try:
            mode = db.execute("PRAGMA journal_mode = WAL").fetchone()
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            # 別の接続が WAL に切り替える間は書き込みロックの解放を待つ。
            db.execute("BEGIN IMMEDIATE")
            db.rollback()
            mode = db.execute("PRAGMA journal_mode = WAL").fetchone()
        if mode != ("wal",):
            raise ValueError("WAL モードを使用できません。ローカルの DB ファイルを指定してください。")
        return db
    except BaseException:
        db.close()
        raise


def enable_compact(db):
    if indexed(db) or db.execute("PRAGMA user_version").fetchone()[0] == 1:
        return
    db.executescript("BEGIN IMMEDIATE;\n" + _INDEX_SCHEMA + "COMMIT;")
    while not indexed(db):
        with db:
            db.execute("BEGIN IMMEDIATE")
            if indexed(db):
                continue
            if _add_page(db, _page(db, _indexed_through(db))) is not None:
                continue
            db.execute("INSERT INTO terms(terms) VALUES('delete-all')")
            _clear_tail(db)
            _activate_index(db)


def _activate_index(db):
    db.execute("DROP INDEX IF EXISTS by_body")
    # 起動済みの収集処理は版 3 のときだけ時刻と圧縮辞書を読む。
    db.execute("PRAGMA user_version = 3")
    db.execute(f"PRAGMA application_id = {_INDEXED_ID}")


def compact(db):
    return db.execute("PRAGMA user_version").fetchone()[0] == 3


def indexed(db):
    return db.execute("PRAGMA application_id").fetchone()[0] == _INDEXED_ID


def dictionary(db, number):
    data, digest = db.execute("SELECT compressed,digest FROM bodies WHERE number=?", (number,)).fetchone()
    try:
        raw = zstd.decompress(data)
    except zstd.ZstdError:
        if number >= 0:
            raise
        raw = None
    if raw is not None and sha256(raw).digest() == digest:
        return zstd.ZstdDict(raw, is_raw=True)
    if number < 0:
        import memory_parity
        check, = db.execute("SELECT protection FROM dictionary_protection WHERE number=?", (number,)).fetchone()
        raw = zstd.decompress(memory_parity.recover(data, check))
        if sha256(raw).digest() == digest:
            return zstd.ZstdDict(raw, is_raw=True)
    raise ValueError("圧縮辞書の本文が一致しません。バックアップを確認してください。")


def save_body(db, digest, raw, record):
    data = zstd.compress(raw, level=17 if indexed(db) else 12)
    shared = None
    large_text = len(raw) >= 16384 and record["kind"] not in _EXCLUDED
    eligible = 512 <= len(raw) <= 1048576 and (indexed(db) or (large_text and compact(db)))
    if eligible:
        base = db.execute("""
            SELECT number FROM dictionaries WHERE project=? AND kind=? ORDER BY number DESC LIMIT 1
        """, (record["project"], record["kind"])).fetchone()
        if base:
            delta = zstd.compress(raw, options={zstd.CompressionParameter.compression_level: 12,
                                                zstd.CompressionParameter.checksum_flag: 1},
                                  zstd_dict=dictionary(db, base[0]))
            threshold = len(data) // 2 if large_text else len(data) - 64
            if len(delta) < threshold:
                data, shared = delta, base[0]
    number = db.execute("INSERT INTO bodies(digest,compressed) VALUES (?,?)", (digest, data)).lastrowid
    if shared:
        db.execute("INSERT INTO dictionary_uses VALUES (?,?)", (number, shared))
    elif eligible:
        db.execute("INSERT INTO dictionaries VALUES (?,?,?)", (number, record["project"], record["kind"]))
    return number


def dictionary_cache(db):
    return lru_cache(maxsize=8)(partial(dictionary, db))


def unpack_body(db, data, base, lookup=None):
    if not base:
        return zstd.decompress(data)
    return zstd.decompress(data, zstd_dict=lookup(base) if lookup else dictionary(db, base))


_SELECT = """
SELECT e.id, e.project, e.kind, e.source, {time} AS recorded_at, d.key, b.compressed, {base}
FROM events e JOIN bodies b ON e.body = b.number
LEFT JOIN event_times t ON t.id = e.id
{joins}
LEFT JOIN decisions d ON d.id = e.id
WHERE """
_CLOCK = "LEFT JOIN event_clock c ON c.sequence=e.sequence"
_TIME = "coalesce(c.time,t.time)"


@contextmanager
def read_snapshot(db):
    if db.in_transaction:
        yield
        return
    changes = db.total_changes
    db.execute("BEGIN")
    try:
        yield
    finally:
        if db.in_transaction and db.total_changes == changes:
            db.rollback()


def _rows(db, where, params, lookup=None):
    # 最終行を受け取った後の辞書と親の読み取りも同じ時点にそろえる。
    with read_snapshot(db):
        yield from _snapshot_rows(db, where, params, lookup)


def _snapshot_rows(db, where, params, lookup):
    if lookup is None:
        lookup = dictionary_cache(db)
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
                   key=key or "", parents=parents, body=unpack_body(db, data, base, lookup).decode())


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
PAGE_EVENTS = 512
_KANJI = {i: chr(33 + i % 90) for i in range(ord("一"), ord("龯") + 1)}


def bigram_masks(text):
    masks = [0] * 8
    for left, right in pairwise(map(ord, text)):
        word, bit = divmod((left * 131 + right) % (63 * len(masks)), 63)
        masks[word] |= 1 << bit
    return masks


def _mask_candidates(needle, params):
    masks = bigram_masks(needle[:QUERY_PREFIX].replace("\0", "\n"))
    tests = []
    for i, mask in enumerate(masks):
        if mask:
            tests.append(f"(b{i} & ?) = ?")
            params.extend((mask, mask))
    return "SELECT number FROM bigrams WHERE mask IN (SELECT mask FROM bigram_masks WHERE " + " AND ".join(tests) + ")"


def _indexed_through(db):
    row = db.execute("SELECT last FROM search_ranges ORDER BY id DESC LIMIT 1").fetchone()
    return row[0] if row else 0


def _page(db, last):
    return db.execute("""
        SELECT e.sequence,e.project,e.kind,coalesce(c.time,t.time,''),b.digest,b.compressed,u.dictionary
        FROM events e LEFT JOIN bodies b ON b.number=e.body
        LEFT JOIN event_times t ON t.id=e.id
        LEFT JOIN event_clock c ON c.sequence=e.sequence
        LEFT JOIN dictionary_uses u ON u.number=e.body
        WHERE e.sequence>? ORDER BY e.sequence LIMIT ?
    """, (last, PAGE_EVENTS))


def _category(kind):
    return 2 if kind in _EXCLUDED else int(kind == "note")


def _add_page(db, rows):
    lookup = dictionary_cache(db)
    last = None
    size = 0
    groups = {}
    for sequence, project, kind, stamp, digest, data, base in rows:
        if data is None:
            raise ValueError(f"検索索引に必要な履歴 {sequence} の本文がありません。")
        raw = unpack_body(db, data, base, lookup)
        if sha256(raw).digest() != digest:
            raise ValueError(f"検索索引の作成中に履歴 {sequence} の本文の不一致を検出しました。")
        text = raw.decode().casefold().replace("\0", "\n")
        scope = (project, _category(kind))
        if groups and size + len(raw) > 8 * 1024 * 1024 and text not in groups.get(scope, {}):
            _write_ranges(db, first, last, groups)
            groups = {}
            size = 0
        if not groups:
            first = sequence
        last = sequence
        entries = groups.setdefault(scope, {})
        if text not in entries:
            size += len(raw)
        entries[text] = max(stamp, entries.get(text, ""))
    if groups:
        _write_ranges(db, first, last, groups)
    return last


def _write_ranges(db, first, last, groups):
    for (project, category), entries in groups.items():
        newest = max(entries.values())
        key = db.execute("""
            INSERT INTO search_ranges(first,last,project,category,newest) VALUES (?,?,?,?,?)
        """, (first, last, project, category, newest)).lastrowid
        # 区切りを挟むと 1 文字も隣接する 2 文字も FTS5 の 3 文字で引ける。
        text = "\n".join(entries)
        chunks = ("\x01".join(text[i:i + 8192]) for i in range(0, len(text), 8192))
        pairs = "\x01" + "\x01".join(chunks) + "\x01"
        # 漢字の 3 文字は索引でだけ短く表し、衝突は本文照合で除く。
        triples = "\x02".join(re.findall("[a-z][a-z0-9]{2,}|[一-龯]{3,}", text))
        terms = pairs + "\x02" + triples.translate(_KANJI)
        db.execute("INSERT INTO range_terms(rowid,text) VALUES(?,?)", (key, terms))


def _clear_tail(db):
    db.execute("DELETE FROM bigrams")
    db.execute("DELETE FROM bigram_masks")


def _range_query(needle):
    prefix = needle[:QUERY_PREFIX].replace("\0", "\n")
    grams = [a + "\x01" + b for a, b in pairwise(prefix)] or ["\x01" + prefix + "\x01"]
    grams.extend(t.translate(_KANJI) for t in re.findall("(?=([a-z][a-z0-9]{2}|[一-龯]{3}))", prefix))
    return " AND ".join('"' + gram.replace('"', '""') + '"' for gram in dict.fromkeys(grams))


def search_ranges(db, projects, needle, prefer_notes, include_all):
    args = list(projects)
    match = ""
    if needle:
        match = "AND id IN (SELECT rowid FROM range_terms WHERE range_terms MATCH ?)"
        args.append(_range_query(needle))
    args.extend((_indexed_through(db), *projects))
    condition = ""
    if not include_all:
        condition = " AND e.kind NOT IN ('tool','unknown')"
        if len(needle) >= 2:
            # 旧版の監視処理は既存の本文を再利用するときマスクを作らない。
            condition += f" AND (e.body IN ({_mask_candidates(needle, args)}) OR e.body NOT IN (SELECT number FROM bigrams))"
    order = "first" if include_all else ("category DESC, " if prefer_notes else "") + "newest DESC, last DESC"
    return db.execute(f"""
        SELECT first,last,project,category,newest FROM search_ranges e
        WHERE {project_filter(projects)} {match}
          {'AND category<>2' if not include_all else ''}
        UNION ALL
        SELECT e.sequence,e.sequence,e.project,
               CASE WHEN e.kind IN ('tool','unknown') THEN 2 WHEN e.kind='note' THEN 1 ELSE 0 END,
               coalesce(c.time,'')
        FROM events e NOT INDEXED LEFT JOIN event_clock c ON c.sequence=e.sequence
        WHERE e.sequence>? AND {project_filter(projects)} {condition}
        ORDER BY {order}
    """, args)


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
        if not found or indexed(db) or not db.execute(lookup, (number,)).fetchone():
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
    if indexed(db):
        last = _indexed_through(db)
        while sequence - last >= PAGE_EVENTS:
            last = _add_page(db, _page(db, last))
            if last == sequence:
                _clear_tail(db)
    return True


def project_filter(projects, *, db=None):
    exact = "e.project IN (" + ",".join("?" for _ in projects) + ")"
    if db is not None:
        column = db.execute("PRAGMA index_info(by_project)").fetchone()
        if column and column[1] == -2:
            suffixes = ",".join(f"substr(?{i},-6)" for i in range(1, len(projects) + 1))
            return f"+{exact} AND substr(e.project,-6) IN ({suffixes})"
    return exact


def records(db: sqlite3.Connection, project: str, *, aliases=(), ids=None) -> Iterator[dict]:
    projects = (project, *aliases)
    if ids is None:
        where = project_filter(projects, db=db)
    else:
        # ID を指定した同期でプロジェクト全件の索引走査を繰り返さない。
        where = "+" + project_filter(projects) + " AND e.id IN (SELECT value FROM json_each(?))"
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


def search(db: sqlite3.Connection, project: str, query: str, limit: int, *,
           prefer_notes=False, aliases=(), include_all=False) -> list[dict]:
    from itertools import islice

    if limit <= 0:
        return []
    needle = query.casefold()
    projects = tuple(dict.fromkeys((project, *aliases)))
    db.execute("SAVEPOINT history_search")
    try:
        if indexed(db):
            groups = _candidate_groups(db, projects, needle, prefer_notes and not include_all, include_all)
        elif include_all:
            hits = (r for r in records(db, project, aliases=projects[1:]) if needle in r["body"].casefold())
            return list(islice(hits, limit))
        else:
            groups = [(False, _legacy_candidates(db, projects, needle, prefer_notes))]
        return _matches(db, groups, needle, limit, prefer_notes, include_all)
    finally:
        if db.in_transaction:
            db.execute("RELEASE history_search")


def _candidate_groups(db, projects, needle, prefer_notes, include_all):
    from itertools import groupby

    ranges = search_ranges(db, projects, needle, prefer_notes, include_all)
    for notes_only, group in groupby(ranges, key=lambda r: prefer_notes and r[3] == 1):
        yield notes_only, _ranked_candidates(db, group, include_all)


def _ranked_candidates(db, ranges, include_all):
    from heapq import heappop_max, heappush_max

    filters = ["e.kind NOT IN ('note','tool','unknown')", "e.kind='note'", "e.kind IN ('tool','unknown')"]
    if not include_all:
        filters[0] += """ AND (e.kind NOT IN ('user','assistant') OR NOT EXISTS (
            SELECT 1 FROM events g WHERE g.kind='unknown' AND g.source GLOB 'guardian_review/codex/*'
            AND g.source='guardian_review/' || substr(e.source,1,instr(e.source,':')-1)))"""
    sql = f"""SELECT e.sequence, e.body, coalesce(c.time,t.time,'') FROM events e NOT INDEXED
              LEFT JOIN event_times t ON t.id=e.id {_CLOCK}
              WHERE e.project=? AND e.sequence BETWEEN ? AND ? AND """
    pending = []
    for first, last, project, category, newest in ranges:
        # 未読範囲の上限を超えた候補だけ順位が確定する。
        bound = ("", -first) if include_all else (newest, last)
        while pending and pending[0][0] >= bound:
            yield heappop_max(pending)[1:]
        for sequence, body, time in db.execute(sql + filters[category], (project, first, last)):
            rank = ("", -sequence) if include_all else (time, sequence)
            heappush_max(pending, (rank, sequence, body))
    while pending:
        yield heappop_max(pending)[1:]


def _dictionary_texts(db, number, base):
    # 同期履歴で辞書がキャッシュに収まらなくなったら、同じ辞書の本文を一緒に調べる。
    for key, data in db.execute("""
        SELECT number,compressed FROM dictionary_uses JOIN bodies USING(number)
        WHERE dictionary=?
    """, (number,)):
        try:
            text = zstd.decompress(data, zstd_dict=base).decode()
        except (zstd.ZstdError, UnicodeDecodeError):
            # 破損は、その本文が実際に検索対象になったときに報告する。
            continue
        yield key, text


def _matches(db, groups, needle, limit, prefer_notes, include_all):
    excluded_bodies = set()
    checked = set()
    matched = {}

    @lru_cache(maxsize=8)
    def lookup(number):
        base = dictionary(db, number)
        cache = lookup.cache_info()
        if number < 0 and number not in checked and cache.currsize == cache.maxsize:
            checked.add(number)
            for key, text in _dictionary_texts(db, number, base):
                if needle in text.casefold():
                    matched[key] = number
                else:
                    excluded_bodies.add(key)
        return base

    def results(selected):
        # 順位を確定してから、返す本文だけを辞書順に読み、元の順序に戻す。
        pending = [(item["dictionary"], i, item["sequence"]) for i, item in enumerate(selected)
                   if "dictionary" in item]
        for _, i, sequence in sorted(pending):
            selected[i] = next(_rows(db, "e.sequence = ?", (sequence,), lookup))
        return selected

    matches = []
    extra_notes = {}
    material_names = {}
    for notes_only, candidates in groups:
        for sequence, body in candidates:
            if body in excluded_bodies:
                continue
            if body in matched:
                project, kind, source = db.execute(
                    "SELECT project,kind,source FROM events WHERE sequence=?", (sequence,)
                ).fetchone()
                record = dict(project=project, kind=kind, source=source, sequence=sequence, dictionary=matched[body])
            else:
                record = next(_rows(db, "e.sequence = ?", (sequence,), lookup))
                if needle not in record["body"].casefold():
                    excluded_bodies.add(body)
                    continue
            if not include_all and record["kind"] == "note":
                key = material_key(record)
                if material_names.setdefault((key, body), record["source"]) != record["source"]:
                    continue
                if prefer_notes and matches:
                    if key != material_key(matches[0]) and len(extra_notes) < limit - 1:
                        extra_notes.setdefault(key, record)
                    if notes_only and len(extra_notes) == limit - 1:
                        break
                    continue
            matches.append(record)
            if len(matches) == limit:
                return results(matches)
    return results((matches + list(extra_notes.values()))[:limit])


def _legacy_candidates(db, projects, needle, prefer_notes):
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
            indexed += " UNION ALL " + _mask_candidates(needle, params)
        where += f" AND e.body IN ({indexed})"
    order = " ORDER BY " + ("(e.kind = 'note') DESC, " if prefer_notes else "")
    clock, timestamp = (_CLOCK, _TIME) if compact(db) else ("", "t.time")
    order += timestamp + " DESC, e.sequence DESC"
    candidates = f"""SELECT e.sequence, e.body FROM events e {index}
                     LEFT JOIN event_times t ON t.id=e.id {clock} WHERE {where}{order}"""
    return db.execute(candidates, params)
