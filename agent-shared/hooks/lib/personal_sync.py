from compression import zstd
import json
import ntpath
import os
from pathlib import Path
import re
import tempfile
from typing import NamedTuple
import unicodedata
import uuid

from memory_store import check_content
import personal_memory as memory


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("JSON のキーが重複しています。各項目を 1 回だけ指定してください。")
    return obj


def inspect(files):
    check_content(dict(paths=list(files), bodies=list(files.values())))
    memory.inspect_files(files)
    names = {}
    for path in files:
        document = Path(path)
        for entry in (document, *document.parents):
            name = entry.as_posix()
            key = unicodedata.normalize("NFD", name.casefold())
            identity = (name, entry == document)
            if names.setdefault(key, identity) != identity:
                raise ValueError("文書やフォルダーの名前が重複します。大文字と小文字の違いも確認してください。")
    if any(ntpath.isreserved(path) for path in files):
        raise ValueError("Windows で使えない文書名があります。名前を変更してから同期してください。")


class Checkpoint(NamedTuple):
    confirmed: tuple[int, str] | None
    pending: list[tuple[int, str]]


def read_chain(folder, checkpoint, origin, initial):
    base = initial
    latest = None
    parent = origin
    generation = 0
    confirmed = checkpoint.confirmed
    paths = sorted(p for p in folder.iterdir() if re.fullmatch(r"[0-9]{16}\.zst", p.name))
    for generation, path in enumerate(paths, 1):
        memory.private(path)
        record = json.loads(zstd.decompress(path.read_bytes()), object_pairs_hook=unique_keys)
        if (path.name != f"{generation:016d}.zst" or not isinstance(record, dict)
                or record.keys() != {"version", "generation", "publication", "files", "parent", "digest"}
                or not isinstance(record["publication"], str) or not re.fullmatch("[0-9a-f]{32}", record["publication"])
                or record["version"] != 1 or record["generation"] != generation
                or not isinstance(record["files"], dict) or not isinstance(record["parent"], str)
                or not re.fullmatch("[0-9a-f]{64}", record["parent"])):
            raise ValueError("交換ファイルの形式や世代が異なります。全世代をバックアップと照合してください。")
        digest = record.pop("digest")
        if digest != memory.manifest(record):
            raise ValueError("交換ファイルの検査に失敗しました。全世代をバックアップと照合してください。")
        if record["parent"] != parent:
            if generation != 1:
                raise ValueError("共有した版が連続していません。交換フォルダーを確認してください。")
            base = None
        parent = digest
        latest = record["files"]
        if confirmed and generation == confirmed[0]:
            if parent != confirmed[1]:
                raise ValueError("同期済みの版が異なります。前回の交換フォルダーを確認してください。")
            base = latest
        elif (generation, parent) in checkpoint.pending:
            base = latest
    if confirmed and generation < confirmed[0]:
        raise ValueError("同期済みの版がありません。前回の交換フォルダーを確認してください。")
    if latest is not None:
        inspect(latest)
    return generation, parent, base, latest


def publish(folder, record):
    data = zstd.compress(json.dumps(record, ensure_ascii=False).encode())
    target = folder / f"{record['generation']:016d}.zst"
    with tempfile.TemporaryDirectory(dir=folder, prefix=".pending-") as tmp:
        pending = Path(tmp) / "snapshot"
        pending.write_bytes(data)
        try:
            os.link(pending, target)
        except FileExistsError:
            raise ValueError("別の端末が新しい版を共有しました。同期を再実行してください。") from None
        if target.read_bytes() != data:
            raise ValueError("書き出した版が一致しません。交換フォルダーを確認してください。")


def merge(base, local, shared):
    merged = {}
    conflicts = {}
    for path in sorted(local.keys() | shared.keys()):
        ours, theirs = local.get(path), shared.get(path)
        if ours == theirs or (base is not None and theirs == base.get(path)):
            text = ours
        elif base is not None and ours == base.get(path):
            text = theirs
        else:
            conflicts[path] = dict(local=ours, shared=theirs)
            continue
        if text is not None:
            merged[path] = text
    if base is not None:
        try:
            for side in (local, shared):
                candidate = merged | {p: side[p] for p in conflicts if p in side}
                if candidate != local and candidate != shared:
                    inspect(candidate)
                if not conflicts:
                    break
        except ValueError:
            return merge(None, local, shared)
    return merged, conflicts


def checkpoint(db):
    tables = {name for name, in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    confirmed = None
    pending = []
    if "personal_sync" in tables:
        confirmed = db.execute("SELECT generation,digest FROM personal_sync").fetchone()
    if "personal_sync_pending" in tables:
        pending = db.execute("SELECT generation,digest FROM personal_sync_pending ORDER BY generation,digest").fetchall()
    return Checkpoint(confirmed, pending)


def confirm(db, generation, digest):
    db.execute("INSERT OR REPLACE INTO personal_sync VALUES(1,?,?)", (generation, digest))
    db.execute("DELETE FROM personal_sync_pending WHERE generation<=?", (generation,))


def sync(directory, show_conflicts, resolution, *, receive_only=False):
    folder = directory / "personal"
    with memory.connect() as db:
        revision = memory.current(db)
        local = memory.read(db, revision)
        first, = db.execute("SELECT revision FROM revisions ORDER BY sequence LIMIT 1").fetchone()
        initial = memory.read(db, first)
        previous = checkpoint(db)
    inspect(local)
    origin = memory.manifest([first, initial])
    try:
        memory.private(directory, directory=True)
        if directory.is_junction() or folder.is_junction():
            raise ValueError("共有先がジャンクションです。交換フォルダーを直接指定してください。")
        if receive_only and not folder.exists():
            raise ValueError("受信する世代がありません。交換フォルダーを確認してください。")
        if not previous.confirmed and not folder.exists():
            if show_conflicts:
                return dict(base=memory.manifest([revision, previous, origin]), conflicts={})
            if resolution:
                raise ValueError("共有した版がありません。交換フォルダーを確認してください。")
            folder.mkdir(mode=0o700, exist_ok=True)
        memory.private(folder, directory=True)
        generation, parent, base, shared = read_chain(folder, previous, origin, initial)
        if receive_only and not generation:
            raise ValueError("受信する世代がありません。交換フォルダーを確認してください。")
    except OSError as exc:
        raise ValueError("交換フォルダーにアクセスできません。接続とアクセス権を確認してください。") from exc
    except (zstd.ZstdError, EOFError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("交換ファイルを読めません。バックアップから全世代を復元してください。") from exc
    merged, conflicts = merge(base, local, shared if shared is not None else initial)
    expected = memory.manifest([revision, previous, parent])
    if show_conflicts:
        return dict(base=expected, conflicts=conflicts)
    if resolution:
        try:
            memory.private(resolution)
            answer = json.loads(resolution.read_bytes(), object_pairs_hook=unique_keys)
        except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("解決ファイルを読めません。アクセス権と JSON の形式を確認してください。") from exc
        if (not conflicts or not isinstance(answer, dict) or answer.get("base") != expected
                or not isinstance(answer.get("changes"), dict) or answer["changes"].keys() != conflicts.keys()):
            raise ValueError("確認した版または対象が異なります。--conflicts で全件を確認し直してください。")
        merged.update({p: text for p, text in answer["changes"].items() if text is not None})
        inspect(merged)
    elif conflicts:
        raise ValueError("文書が競合しています。--conflicts で両方の内容を確認してください。")
    published = not receive_only and merged != shared
    if published:
        record = dict(version=1, generation=generation + 1, publication=uuid.uuid4().hex,
                      parent=parent, files=merged)
        record["digest"] = memory.manifest(record)
    with memory.connect(write=True) as db:
        if revision != memory.current(db) or previous != checkpoint(db):
            raise ValueError("同期中に端末の版が変わりました。同期を再実行してください。")
        if merged != local:
            revision = memory.append(db, uuid.uuid4().hex, merged, "別の端末と個人記憶を同期")
        db.execute("""CREATE TABLE IF NOT EXISTS personal_sync(
            slot INTEGER NOT NULL PRIMARY KEY CHECK(slot=1),
            generation INTEGER NOT NULL CHECK(generation>0),
            digest TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS personal_sync_pending(
            generation INTEGER NOT NULL CHECK(generation>0),
            digest TEXT NOT NULL,
            PRIMARY KEY(generation,digest))""")
        if generation:
            confirm(db, generation, parent)
        if published:
            db.execute("INSERT OR IGNORE INTO personal_sync_pending VALUES(?,?)",
                       (record["generation"], record["digest"]))
    if published:
        try:
            publish(folder, record)
        except OSError as exc:
            raise ValueError("交換フォルダーに保存できません。接続と書き込み権限、空き容量、"
                             "ハードリンクへの対応を確認してください。") from exc
        generation = record["generation"]
        with memory.connect(write=True) as db:
            if (generation, record["digest"]) in checkpoint(db).pending:
                confirm(db, generation, record["digest"])
    return dict(revision=revision, generation=generation, published=published)
