from contextlib import contextmanager
from compression import zstd
import json
import ntpath
import os
from pathlib import Path
import re
import unicodedata
import uuid

from memory_store import check_content
import personal_memory as memory


@contextmanager
def exchange_lock(path):
    try:
        memory.private(path)
    except FileNotFoundError:
        pass
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.lockf(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
        except OSError as exc:
            raise ValueError("交換フォルダーをロックできません。接続と別の同期の終了を確認してから再実行してください。") from exc
        yield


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


def hashes(files):
    return {p: memory.digest(text) for p, text in files.items()}


def read_latest(path):
    memory.private(path)
    try:
        record = json.loads(zstd.decompress(path.read_bytes()), object_pairs_hook=unique_keys)
    except (zstd.ZstdError, EOFError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("交換ファイルを読めません。バックアップと照合してください。") from exc
    if (not isinstance(record, dict) or record.keys() != {"origin", "files", "digest"}
            or not isinstance(record["origin"], str) or not re.fullmatch("[0-9a-f]{64}", record["origin"])
            or not isinstance(record["files"], dict) or record.pop("digest") != memory.manifest(record)):
        raise ValueError("交換ファイルの検査に失敗しました。バックアップと照合してください。")
    inspect(record["files"])
    return record["origin"], record["files"]


def merge(base, local, shared):
    return merge_hashes(hashes(base) if base is not None else None, local, shared)


def merge_hashes(base, local, shared):
    local_hashes, shared_hashes = hashes(local), hashes(shared)
    merged = {}
    conflicts = {}
    for path in sorted(local.keys() | shared.keys()):
        ours, theirs = local.get(path), shared.get(path)
        if ours == theirs or (base is not None and shared_hashes.get(path) == base.get(path)):
            text = ours
        elif base is not None and local_hashes.get(path) == base.get(path):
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
            return merge_hashes(None, local, shared)
    return merged, conflicts


def sync(directory, show_conflicts, resolution, *, receive_only=False, before_publish=None, folder_id=None):
    folder = directory / "personal"
    try:
        memory.private(directory, directory=True)
        if directory.is_junction() or folder.is_junction():
            raise ValueError("共有先がジャンクションです。交換フォルダーを直接指定してください。")
        if folder.exists() or folder.is_symlink():
            memory.private(folder, directory=True)
        elif not show_conflicts:
            if receive_only or resolution:
                raise ValueError("共有した版がありません。交換フォルダーを確認してください。")
            folder.mkdir(mode=0o700, exist_ok=True)
            memory.private(folder, directory=True)
        if show_conflicts or receive_only:
            return exchange(folder, show_conflicts, resolution, receive_only, before_publish, folder_id)
        with exchange_lock(directory / ".personal-sync.lock"):
            legacy_lock = folder / ".sync"
            if legacy_lock.exists() or legacy_lock.is_symlink():
                raise ValueError("旧版の同期を確認してください。同期が終わってから再実行してください。")
            candidate = folder / ".snapshot-pending"
            try:
                memory.private(candidate)
            except FileNotFoundError:
                pass
            else:
                candidate.unlink()
            try:
                return exchange(folder, show_conflicts, resolution, receive_only, before_publish, folder_id)
            finally:
                candidate.unlink(missing_ok=True)
    except OSError as exc:
        raise ValueError("交換フォルダーを使用できません。接続とアクセス権、空き容量を確認してください。") from exc


def exchange(folder, show_conflicts, resolution, receive_only, before_publish, folder_id):
    if folder_id is None:
        table, slot, declaration = "personal_sync_base", 1, "INTEGER NOT NULL PRIMARY KEY CHECK(slot=1)"
    else:
        table, slot, declaration = "personal_folder_sync_base", folder_id, "TEXT NOT NULL PRIMARY KEY"

    def checkpoint(db):
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name=?", (table,)).fetchone():
            return db.execute(f"SELECT origin,hashes FROM {table} WHERE slot=?", (slot,)).fetchone()

    with memory.connect() as db:
        revision = memory.current(db)
        local = memory.read(db, revision)
        first = memory.first_revision(db)
        initial = memory.read(db, first)
        previous = checkpoint(db)

    def verify_local(db, *, published=False):
        changed = memory.current(db) != revision
        if checkpoint(db) != previous or (changed and not published):
            raise ValueError("同期中に端末の記憶が変わりました。同期を再実行してください。")
        return changed

    inspect(local)
    origin = memory.manifest([first, initial])
    if folder.exists() and any(re.fullmatch(r"[0-9]{16}\.zst", path.name) for path in folder.iterdir()):
        raise ValueError("旧形式の交換ファイルがあります。交換フォルダーを確認してください。")
    target = folder / "latest.zst"
    shared = None
    if target.exists() or target.is_symlink():
        source, shared = read_latest(target)
        if previous:
            if previous[0] != source:
                raise ValueError("同期元が異なります。前回の交換フォルダーを確認してください。")
            base = json.loads(previous[1])
        else:
            fresh = first == memory.manifest(memory.INITIAL_FILES)[:32] and initial == memory.INITIAL_FILES
            base = hashes(initial) if source == origin or fresh else None
        origin = source
        merged, conflicts = merge_hashes(base, local, shared)
    elif previous or receive_only or resolution:
        raise ValueError("共有した版がありません。交換フォルダーを確認してください。")
    else:
        merged, conflicts = local, {}
    context = [revision, previous, origin, shared]
    if folder_id is not None:
        context.append(folder_id)
    expected = memory.manifest(context)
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
    publish = not receive_only and merged != shared
    if publish:
        record = dict(origin=origin, files=merged)
        record["digest"] = memory.manifest(record)
        payload = json.dumps(record, ensure_ascii=False).encode()
        if before_publish is not None:
            before_publish(payload, merged)
        with memory.connect() as db:
            verify_local(db)
        candidate = folder / ".snapshot-pending"
        with candidate.open("xb") as out:
            out.write(zstd.compress(payload))
        if read_latest(candidate) != (origin, merged):
            raise ValueError("書き出した版が一致しません。交換フォルダーを確認してください。")
        with memory.connect() as db:
            verify_local(db)
        os.replace(candidate, target)
    with memory.connect(write=True) as db:
        changed = verify_local(db, published=publish)
        if not changed and merged != local:
            memory.append(db, uuid.uuid4().hex, merged, "別の端末と個人記憶を同期")
        synced = shared if receive_only else merged
        values = (slot, origin, json.dumps(hashes(local if changed else synced)))
        db.execute(f"""CREATE TABLE IF NOT EXISTS {table}(
            slot {declaration},
            origin TEXT NOT NULL, hashes TEXT NOT NULL)""")
        db.execute(f"INSERT OR REPLACE INTO {table} VALUES(?,?,?)", values)
    if changed:
        raise ValueError("共有先への書き込み中に端末の記憶が変わりました。同期を再実行してください。")
    return dict(current=merged == synced)
