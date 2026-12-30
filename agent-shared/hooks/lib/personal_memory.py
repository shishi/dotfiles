import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import sqlite3
import stat
import tempfile
import uuid

STATE = Path.home() / ".local" / "state" / "agent-memory"
DATABASE = STATE / "personal.sqlite3"
MARKER = STATE / "personal.active"
INITIAL_FILES = {
    "MEMORY.md": "# 個人記憶\n\n- [全体方針](CORE.md)\n- [記録の書き方](CONVENTIONS.md)\n",
    "CORE.md": "# 全体方針\n",
    "CONVENTIONS.md": "# 記録の書き方\n",
}
APPLICATION_ID = 0x504D4531
SCHEMA = f"""
CREATE TABLE revisions(
    sequence INTEGER NOT NULL PRIMARY KEY,
    revision TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL,
    message TEXT NOT NULL,
    manifest TEXT NOT NULL
);
CREATE TABLE contents(
    digest TEXT NOT NULL PRIMARY KEY,
    body TEXT NOT NULL
);
CREATE TABLE documents(
    revision TEXT NOT NULL REFERENCES revisions(revision),
    path TEXT NOT NULL,
    digest TEXT NOT NULL REFERENCES contents(digest),
    PRIMARY KEY(revision, path)
);
CREATE TABLE decisions(
    revision TEXT NOT NULL,
    scope TEXT NOT NULL,
    key TEXT NOT NULL,
    path TEXT NOT NULL,
    start INTEGER NOT NULL,
    stop INTEGER NOT NULL,
    PRIMARY KEY(revision, scope, key),
    FOREIGN KEY(revision, path) REFERENCES documents(revision, path)
);
PRAGMA application_id={APPLICATION_ID};
PRAGMA user_version=1;
"""


class RevisionConflict(ValueError):
    pass


def active():
    for path in (MARKER, DATABASE, *STATE.glob("personal.sqlite3-*")):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def private(path, directory=False):
    info = path.lstat()
    if not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode) or (
            os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError("個人記憶の保存先を確認してください。所有者だけがアクセスできる場所を指定してください。")


@contextlib.contextmanager
def connect(write=False):
    private(STATE, True)
    private(MARKER)
    private(DATABASE)
    mode = "rw" if write else "ro"
    with contextlib.closing(sqlite3.connect(DATABASE.as_uri() + "?mode=" + mode, uri=True)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        if (db.execute("PRAGMA application_id").fetchone() != (APPLICATION_ID,) or
                db.execute("PRAGMA user_version").fetchone() != (1,)):
            raise ValueError("個人記憶 DB の形式が異なります。バックアップを確認してください。")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def manifest(paths):
    return digest(json.dumps(paths, sort_keys=True))


def first_revision(db):
    return db.execute("SELECT revision FROM revisions ORDER BY sequence LIMIT 1").fetchone()[0]


def current(db):
    result = db.execute("SELECT revision FROM revisions ORDER BY sequence DESC LIMIT 1").fetchone()
    if not result:
        raise ValueError("個人記憶の版がありません。バックアップを確認してください。")
    return result[0]


def tree(db, revision):
    paths = dict(db.execute("SELECT path,digest FROM documents WHERE revision=? ORDER BY path", (revision,)))
    if db.execute("SELECT manifest FROM revisions WHERE revision=?", (revision,)).fetchone() != (manifest(paths),):
        raise ValueError("指定の版を読み取れません。revisions で版を確認してください。")
    return paths


def body(db, oid):
    row = db.execute("SELECT body FROM contents WHERE digest=?", (oid,)).fetchone()
    if not row or digest(row[0]) != oid:
        raise ValueError("本文の検査に失敗しました。バックアップを確認してください。")
    return row[0]


def read(db, revision, paths=None):
    index = tree(db, revision)
    if paths is not None and not index.keys() >= set(paths):
        raise ValueError("指定の版に文書がありません。索引を確認してください。")
    return {path: body(db, index[path]) for path in (index if paths is None else paths)}


def validate_path(path):
    if (not isinstance(path, str) or PureWindowsPath(path).drive or
            any(c in path for c in "\0\n\r\t\\:") or
            any(p in ("", ".", "..") or p.lower() == ".git" for p in path.split("/"))):
        raise ValueError("文書の相対パスを確認してください。")


def inspect_files(files):
    from memory_snapshot import decision_paths, decisions, scan

    if "MEMORY.md" not in files:
        raise ValueError("索引がありません。MEMORY.md を含めてください。")
    for path, text in files.items():
        validate_path(path)
        if not isinstance(text, str) or "\0" in text:
            raise ValueError("文書には UTF-8 のテキストを指定してください。")
        if any(p.as_posix() in files for p in Path(path).parents):
            raise ValueError("文書とディレクトリの名前が重複しています。パスを確認してください。")
    scan("\n".join([*files, *files.values()]))
    links = decision_paths(files["MEMORY.md"])
    return decisions({p: text for p, text in files.items() if p in links})


def append(db, rev, files, message):
    from memory_snapshot import scan

    if not message.strip():
        raise ValueError("変更の理由を指定してください。")
    scan(message)
    entries = inspect_files(files)
    paths = {p: digest(text) for p, text in files.items()}
    db.execute("INSERT INTO revisions(revision,created,message,manifest) VALUES(?,?,?,?)",
               (rev, datetime.now(timezone.utc).isoformat(), message, manifest(paths)))
    db.executemany("INSERT OR IGNORE INTO contents VALUES(?,?)", ((paths[p], text) for p, text in files.items()))
    db.executemany("INSERT INTO documents VALUES(?,?,?)", ((rev, p, oid) for p, oid in paths.items()))
    db.executemany("INSERT INTO decisions VALUES(?,?,?,?,?,?)",
                   ((rev, d.scope, d.key, d.path, d.start, d.end) for d in entries.values()))
    if read(db, rev) != files:
        raise ValueError("保存結果が一致しません。保存先を確認してください。")
    return rev


def status():
    with connect() as db:
        rev = current(db)
        files = read(db, rev)
        entries = inspect_files(files)
        locations = {(d.scope, d.key, d.path, d.start, d.end) for d in entries.values()}
        if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or
                db.execute("PRAGMA foreign_key_check").fetchone() or
                set(db.execute("SELECT scope,key,path,start,stop FROM decisions WHERE revision=?", (rev,))) != locations):
            raise ValueError("個人記憶の整合性を確認できません。バックアップを確認してください。")
        return dict(backend="sqlite", primary=True, revision=rev, db=str(DATABASE),
                    files=len(files), decisions=len(entries))


def initialize():
    return adopt(manifest(INITIAL_FILES)[:32], INITIAL_FILES, None)


def adopt(revision, files, verify_source, source=None):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    private(STATE, True)
    if active():
        raise ValueError("個人記憶 DB または切り替え設定が既にあります。status で確認してください。")
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        candidate = Path(tmp) / "personal.sqlite3"
        with contextlib.closing(sqlite3.connect(candidate)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(SCHEMA)
            with db:
                append(db, revision, files, "main の確定版を移行" if verify_source else "個人記憶を作成")
            if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or read(db, revision) != files:
                raise ValueError("移行結果が一致しません。保存先を確認してください。")
        if verify_source:
            verify_source()
        marker = Path(tmp) / "personal.active"
        marker.touch(mode=0o600)
        if source is not None:
            info = source.stat()
            marker.write_text(json.dumps(dict(path=str(source), device=info.st_dev, inode=info.st_ino)), encoding="utf-8")
        os.link(candidate, DATABASE)
        os.link(marker, MARKER)
    return status()


def checkout(directory, revision):
    with connect() as db:
        revision = revision or current(db)
        files = read(db, revision)
    inspect_files(files)
    directory.mkdir(mode=0o700)
    for name, text in files.items():
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(text.encode())
    return dict(revision=revision, files=len(files))


def diff(base, directory, paths):
    from memory_snapshot import scan

    directory = directory.resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("checkout で作成したディレクトリを指定してください。")
    with connect() as db:
        before = read(db, base)
    changes = {}
    for name in paths:
        validate_path(name)
        target = directory / name
        if target.resolve() != target or target.is_symlink():
            raise ValueError("リンクを文書に指定できません。通常ファイルを選んでください。")
        try:
            text = target.read_bytes().decode()
        except FileNotFoundError:
            if name not in before:
                raise ValueError("指定した文書がありません。相対パスを確認してください。") from None
            text = None
        if text != before.get(name):
            scan(name)
            if text is not None:
                scan(text)
            changes[name] = text
    return dict(base=base, changes=changes)


def patched(files, base, patch, paths=None):
    if not patch.is_file():
        raise ValueError("差分ファイルを読めません。通常のファイルを指定してください。")
    data = json.loads(patch.read_bytes())
    if not isinstance(data, dict) or data.get("base") != base or not isinstance(data.get("changes"), dict):
        raise ValueError("版または差分の形式が異なります。diff で差分を作り直してください。")
    changes = data["changes"]
    if paths is not None and set(paths) != changes.keys():
        raise ValueError("差分と保存対象が異なります。変更したパスだけを指定してください。")
    result = files.copy()
    for path, text in changes.items():
        validate_path(path)
        if text is None:
            if path not in files:
                raise ValueError("削除対象が見つかりません。差分を確認してください。")
            del result[path]
        else:
            result[path] = text
    return result


def update(base, message, edit):
    with connect(write=True) as db:
        latest = current(db)
        if base is not None and latest != base:
            raise RevisionConflict("編集中に確定版が変わりました。最新版で変更を確認し直してください。")
        files = read(db, latest)
        after = edit(db, files)
        if after == files:
            return latest
        return append(db, uuid.uuid4().hex, after, message)
