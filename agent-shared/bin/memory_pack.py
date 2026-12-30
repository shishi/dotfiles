"""収集済みの本文をローカルで共有する Zstandard 辞書にまとめる。"""

from compression import zstd
from hashlib import sha256

import memory_parity
import memory_store as store


BATCH = 8192
FRAME_BYTES = 4 * 1024 * 1024
BATCH_BYTES = 16 * 1024 * 1024
OPTIONS = {zstd.CompressionParameter.compression_level: 19, zstd.CompressionParameter.checksum_flag: 1}


def enabled(db):
    return db.execute("SELECT 1 FROM sqlite_schema WHERE name='packing_progress'").fetchone() is not None


def enable(db):
    if not store.indexed(db) or enabled(db):
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        if enabled(db):
            return
        db.execute("CREATE TABLE packing_progress (next_number INTEGER PRIMARY KEY NOT NULL)")
        db.execute("INSERT INTO packing_progress SELECT coalesce(max(number),0)+1 FROM bodies")
        db.execute("""CREATE TABLE dictionary_protection (
                      number INTEGER PRIMARY KEY NOT NULL REFERENCES dictionaries(number),
                      protection BLOB NOT NULL)""")
        db.execute("CREATE INDEX by_archive_body ON events(body)")
        db.execute("CREATE INDEX by_dictionary_use ON dictionary_uses(dictionary)")
        db.execute("DROP INDEX IF EXISTS by_project")
        db.execute("CREATE INDEX by_project ON events(substr(project,-6))")


def _groups(db, first):
    lookup = store.dictionary_cache(db)
    pending = []
    total = 0
    rows = db.execute("""
        SELECT b.number,b.digest,b.compressed,u.dictionary,
               (SELECT kind FROM events WHERE body=b.number LIMIT 1)
        FROM bodies b LEFT JOIN dictionary_uses u USING(number)
        WHERE b.number>=? ORDER BY b.number LIMIT ?
    """, (first, BATCH))
    for number, digest, data, base, kind in rows:
        raw = store.unpack_body(db, data, base, lookup)
        if sha256(raw).digest() != digest:
            raise ValueError(f"履歴本文 {number} のハッシュが一致しません。")
        pending.append((kind, number, digest, raw))
        total += len(raw)
        if total >= BATCH_BYTES:
            break
    return pending


def _frames(rows):
    frame = []
    size = 0
    for kind, number, digest, raw in sorted(rows, key=lambda row: row[0] or ""):
        if not kind or len(raw) > FRAME_BYTES:
            continue
        if frame and (size + len(raw) > FRAME_BYTES or len(frame) >= 1024):
            yield frame
            frame, size = [], 0
        frame.append((number, digest, raw))
        size += len(raw)
    if frame:
        yield frame


def _compress(frame):
    number = -min(row[0] for row in frame)
    # UTF-8 の本文が辞書そのものと同じバイト列になることを防ぐ。
    raw = b"\xff" + number.to_bytes(8, signed=True) + b"".join(row[2] for row in frame)
    data = zstd.compress(raw, options=OPTIONS)
    dictionary = zstd.ZstdDict(zstd.decompress(data), is_raw=True)
    bodies = []
    for key, digest, text in frame:
        encoded = zstd.compress(text, zstd_dict=dictionary.as_digested_dict, options=OPTIONS)
        if sha256(zstd.decompress(encoded, zstd_dict=dictionary)).digest() != digest:
            raise ValueError(f"辞書圧縮後の履歴本文 {key} が一致しません。")
        bodies.append((key, digest, encoded))
    return (number, sha256(raw).digest(), data), memory_parity.protect(data), bodies


def _next(db):
    return db.execute("SELECT next_number FROM packing_progress").fetchone()[0]


def _pack_batch(db, finish):
    with store.read_snapshot(db):
        first = _next(db)
        if not finish and not db.execute("SELECT 1 FROM bodies WHERE number>=?", (first + BATCH - 1,)).fetchone():
            return False
        rows = _groups(db, first)
    if not rows:
        return False
    last = rows[-1][1]
    frames = [_compress(frame) for frame in _frames(rows) if len(frame) > 1]
    with db:
        db.execute("BEGIN IMMEDIATE")
        if first != _next(db):
            return False
        # 対象外の本文が参照する辞書は元のまま残す。
        frames = [f for f in frames if not db.execute("SELECT 1 FROM bodies WHERE digest=?", (f[0][1],)).fetchone()]
        included = {key for _, _, bodies in frames for key, _, _ in bodies}
        protected = {base for key, base in db.execute("""
            SELECT number,dictionary FROM dictionary_uses WHERE dictionary BETWEEN ? AND ?
        """, (first, last)) if key not in included}
        db.execute("PRAGMA defer_foreign_keys=ON")
        for dictionary, parity, bodies in frames:
            bodies = [row for row in bodies if row[0] not in protected]
            if not bodies:
                continue
            keys = [(row[0],) for row in bodies]
            db.executemany("DELETE FROM dictionary_uses WHERE number=?", keys)
            db.executemany("DELETE FROM dictionaries WHERE number=?", keys)
            db.executemany("DELETE FROM bodies WHERE number=?", keys)
            db.execute("INSERT INTO bodies VALUES(?,?,?)", dictionary)
            db.execute("INSERT INTO dictionaries VALUES(?,'*','archive')", (dictionary[0],))
            db.execute("INSERT INTO dictionary_protection VALUES(?,?)", (dictionary[0], parity))
            db.executemany("INSERT INTO bodies VALUES(?,?,?)", bodies)
            db.executemany("INSERT INTO dictionary_uses VALUES(?,?)", ((k, dictionary[0]) for k, in keys))
        db.execute("UPDATE packing_progress SET next_number=?", (last + 1,))
        db.execute("INSERT INTO range_terms(range_terms,rank) VALUES ('merge',-512)")
    return True


def pack(db, *, finish=False):
    if not enabled(db):
        return
    while _pack_batch(db, finish):
        if not finish:
            return
