from collections import Counter
from compression import zstd
from contextlib import closing
from datetime import datetime
from functools import cache, lru_cache, partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks/lib"))
from git_bash import bash
import memory_extra
import memory_pack
import memory_sources as sources
import memory_store as store
import personal_memory as personal


HOME = Path.home()
STATE = Path(os.getenv("XDG_STATE_HOME") or HOME / ".local/state")
CODEX = Path(os.getenv("CODEX_HOME") or HOME / ".codex")
CLAUDE = Path(os.getenv("CLAUDE_CONFIG_DIR") or HOME / ".claude")
HOOK = Path(__file__).resolve().parents[1] / "hooks/inject-memory.sh"
IMPORT_SOURCE = Path(os.environ["AGENT_MEMORY_DIR"]) if os.getenv("AGENT_MEMORY_DIR") else None
NOTE_ROOTS = (("agent-notes", STATE / "agent-notes"), ("claude/plans", CLAUDE / "plans"),
              ("codex/plans", CODEX / "plans"), ("kata-research", STATE / "kata-research"))
ERRORS = (ValueError, OSError, EOFError, sqlite3.Error, zstd.ZstdError, subprocess.SubprocessError,
          KeyError, TypeError, OverflowError, RuntimeError)
# pythonw.exe から起動した子は、指定しないと毎回ウィンドウを開く。
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SCHEMA = """
CREATE TABLE IF NOT EXISTS collection_start (
    slot INTEGER PRIMARY KEY NOT NULL CHECK(slot=1),
    since REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS paused_materials (
    slot INTEGER PRIMARY KEY NOT NULL REFERENCES collection_start(slot)
);
CREATE TABLE IF NOT EXISTS earlier_sessions (
    digest BLOB PRIMARY KEY NOT NULL
);
CREATE TABLE IF NOT EXISTS earlier_transcripts (
    digest BLOB PRIMARY KEY NOT NULL,
    size INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS resumed_workspaces (
    digest BLOB PRIMARY KEY NOT NULL,
    last_activity REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS material_baseline (
    slot INTEGER PRIMARY KEY NOT NULL REFERENCES collection_start(slot)
);
CREATE TABLE IF NOT EXISTS earlier_materials (
    digest BLOB PRIMARY KEY NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_baselines (
    digest BLOB PRIMARY KEY NOT NULL
);
CREATE TABLE IF NOT EXISTS collected_files (
    source TEXT PRIMARY KEY NOT NULL,
    stamp TEXT NOT NULL,
    accepted INTEGER NOT NULL,
    skipped INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_errors (
    source TEXT PRIMARY KEY NOT NULL,
    error TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY NOT NULL,
    started_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS session_parents (
    child_id TEXT PRIMARY KEY NOT NULL REFERENCES sessions(id),
    parent_id TEXT NOT NULL,
    CHECK(child_id <> parent_id)
);
CREATE TABLE IF NOT EXISTS session_roots (
    id TEXT NOT NULL REFERENCES sessions(id),
    priority INTEGER NOT NULL,
    digest BLOB NOT NULL,
    PRIMARY KEY (id, priority)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS transcript_offsets (
    source TEXT PRIMARY KEY NOT NULL REFERENCES collected_files(source),
    project TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    line_count INTEGER NOT NULL,
    user_role TEXT NOT NULL,
    digest BLOB NOT NULL
);
"""


def project_hash(label):
    return sha256(os.fsencode(label)).hexdigest()


def checkout(path):
    metadata = path / ".git"
    return metadata.is_file() or (metadata / "HEAD").is_file()


@cache
def project_names(cwd: Path) -> tuple[str, ...]:
    if cwd.is_absolute() and cwd.is_dir() and any(checkout(root) for root in (cwd, *cwd.parents)):
        result = subprocess.run([bash(), HOOK, "history-projects"], input=json.dumps({"cwd": str(cwd)}),
                                cwd=cwd, creationflags=NO_WINDOW,
                                capture_output=True, encoding="utf-8", check=True)
        names = tuple(name for name in result.stdout.splitlines() if re.fullmatch(r"[a-zA-Z0-9_.-]+", name))
        if names:
            return names
    return (project_hash(cwd),)


def project_for(cwd: Path) -> str:
    return project_names(cwd)[0]


def directory(path, fmt, *, header_only=False):
    with sources.open_transcript(path) as stream:
        for line in stream:
            if not line.strip():
                continue
            record = sources.object_of(json.loads(line))
            if fmt == "codex":
                record = sources.object_of(record.get("payload"))
            cwd = record.get("cwd")
            if isinstance(cwd, str) and cwd and "\0" not in cwd and Path(cwd).is_absolute():
                return Path(cwd)
            if header_only and (fmt == "codex" or record.get("type") in ("assistant", "user")):
                break
    return None


def last_records(path):
    with path.open("rb") as stream:
        offset = stream.seek(0, os.SEEK_END)
        tail = []
        while offset:
            count = min(offset, 8192)
            offset -= count
            stream.seek(offset)
            lines = stream.read(count).split(b"\n")
            if len(lines) == 1:
                tail.append(lines[0])
                continue
            lines[-1] += b"".join(reversed(tail))
            tail = [lines.pop(0)]
            for line in reversed(lines):
                if line.strip():
                    yield sources.object_of(json.loads(line))
        first = b"".join(reversed(tail))
        if first.strip():
            yield sources.object_of(json.loads(first))


def claude_sessions():
    registry = CLAUDE / "sessions"
    if os.name != "posix" or not registry.is_dir():
        return None
    active = set()
    for path in registry.glob("*.json"):
        try:
            record = json.loads(path.read_bytes())
            pid = int(record["pid"])
            if pid > 0:
                os.kill(pid, 0)
                active.add(record["sessionId"])
        except ProcessLookupError:
            continue
        except (OSError, KeyError, TypeError, ValueError):
            return None
    return active


@lru_cache(maxsize=8192)
def unfinished_tool(path, fmt, file_stamp):
    completed = set()
    for record in last_records(path):
        if fmt == "codex":
            payload = sources.object_of(record.get("payload"))
            kind = payload.get("type")
            if kind in ("task_started", "task_complete", "turn_aborted") or payload.get("phase") == "final_answer":
                break
            if kind in ("custom_tool_call_output", "function_call_output"):
                completed.add(payload.get("call_id"))
            if kind in ("custom_tool_call", "function_call") and payload.get("call_id") not in completed:
                return True
        else:
            message = sources.object_of(record.get("message"))
            if message.get("stop_reason") in ("end_turn", "stop_sequence"):
                break
            content = message.get("content")
            if isinstance(content, list):
                for part in content:
                    block = sources.object_of(part)
                    if block.get("type") == "tool_result":
                        completed.add(block.get("tool_use_id"))
                    if block.get("type") == "tool_use" and block.get("id") not in completed:
                        return True
            if record.get("type") == "user" and isinstance(content, str):
                break
    return False


def files(root, *, omit=()):
    if root.is_symlink():
        return
    if root.is_file():
        yield root
    elif root.is_dir():
        def fail(error):
            raise error
        for base, children, names in root.walk(on_error=fail):
            if omit:
                children[:] = [child for child in children if child not in omit]
            for name in names:
                path = base / name
                if not path.is_symlink() and path.is_file():
                    yield path


def conversations():
    for root in (CODEX / "sessions", CODEX / "archived_sessions"):
        for path in files(root):
            if path.name.endswith((".jsonl", ".jsonl.zst")):
                yield "codex/" + path.name.removesuffix(".zst"), path, "codex"
    for path in files(CLAUDE / "projects"):
        if path.name.endswith((".jsonl", ".jsonl.zst")):
            name = path.name.removesuffix(".zst")
            if path.parent.name == "subagents":
                name = path.parents[1].name + "/subagents/" + name
            yield "claude/" + name, path, "claude"
    for name in ("events.jsonl", "checks.jsonl"):
        path = HOME / ".local/state/kata" / name
        if path.is_file() and not path.is_symlink() and not path.parent.is_symlink():
            yield "kata/" + name, path, "kata"


def identifier(value):
    return sha256(value.encode()).digest()


SESSION_UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")


def session_name(source):
    name = source.split("/")[1].removesuffix(".jsonl")
    match = SESSION_UUID.search(name)
    return match[0] if match else name


def session_header(path, fmt):
    with sources.open_transcript(path) as stream:
        for line in stream:
            if not line.strip():
                continue
            record = sources.object_of(json.loads(line))
            meta = sources.object_of(record.get("payload")) if fmt == "codex" else record
            timestamp = sources.utc_timestamp(meta.get("timestamp") or record.get("timestamp"))
            if fmt == "codex" or timestamp or record.get("type") in ("user", "assistant"):
                spawn = sources.object_of(sources.object_of(meta.get("source")).get("subagent"))
                parent = (meta.get("parent_thread_id") or meta.get("parentSessionId")
                          or sources.object_of(spawn.get("thread_spawn")).get("parent_thread_id"))
                session = meta.get("sessionId") or meta.get("session_id") or meta.get("id")
                if fmt == "claude" and path.parent.name == "subagents":
                    parent = path.parents[1].name
                    session = meta.get("agentId") or path.name.removesuffix(".zst").removesuffix(".jsonl")
                return (sources.string_of(session), sources.string_of(parent),
                        datetime.fromisoformat(timestamp).timestamp() if timestamp else None)
    return "", "", None


def enabled_since(db):
    row = db.execute("SELECT since FROM collection_start").fetchone()
    return row[0] if row else None


def material_state(db):
    return "paused" if db.execute("SELECT 1 FROM paused_materials").fetchone() else "active"


def set_material_state(db, *, paused):
    with db:
        if paused:
            db.execute("INSERT OR IGNORE INTO paused_materials VALUES (1)")
        else:
            db.execute("DELETE FROM paused_materials")
    return material_state(db)


def record_error(db, source, error):
    with db:
        db.execute("INSERT OR REPLACE INTO collection_errors VALUES (?,?)", (source, type(error).__name__))
    print(json.dumps(dict(source=source, error=type(error).__name__)), file=sys.stderr, flush=True)


def enable(db):
    since = enable_conversations(db)
    store.enable_compact(db)
    memory_pack.enable(db)
    for source, project in prior_reviews(db):
        with db:
            row = sources.entry(project, "unknown", "guardian_review/" + source, "",
                                "guardian_review", ("guardian_review", source))
            store.check_content(row)
            store.put(db, row)
            db.execute("UPDATE transcript_offsets SET user_role='guardian_review' WHERE source=?", (source,))
    try:
        initialize_materials(db)
    except ERRORS as error:
        record_error(db, "material-baseline", error)
    return since


def prior_reviews(db):
    offsets = {name: (project, count, digest) for name, project, count, digest in db.execute("""
        SELECT source, project, byte_count, digest FROM transcript_offsets
        WHERE source GLOB 'codex/*' AND user_role='unknown'
    """)}
    if not offsets:
        return
    for source, path, fmt in conversations():
        if fmt != "codex" or source not in offsets:
            continue
        project, count, digest = offsets[source]
        try:
            with sources.open_transcript(path) as stream:
                header = sources.object_of(json.loads(next((line for line in stream if line.strip()), b"{}")))
                if (header.get("type") != "session_meta" or
                        sources.object_of(header.get("payload")).get("thread_source") != "guardian_review"):
                    continue
                stream.seek(0)
                checksum = sha256()
                while count and (chunk := stream.read(min(1024 * 1024, count))):
                    count -= len(chunk)
                    checksum.update(chunk)
                if not count and checksum.digest() == digest:
                    yield source, project
        except ERRORS as error:
            print(json.dumps(dict(source=source, error=type(error).__name__)), file=sys.stderr)


def enable_conversations(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        since = enabled_since(db)
        if since is not None:
            if not db.execute("SELECT 1 FROM earlier_transcripts LIMIT 1").fetchone():
                previous = {row[0] for row in db.execute("SELECT digest FROM earlier_sessions")}
                for source, path, fmt in conversations():
                    if fmt != "kata" and path.suffix != ".zst" and identifier(session_name(source)) in previous:
                        stat = path.stat()
                        if stat.st_mtime <= since:
                            db.execute("INSERT OR IGNORE INTO earlier_transcripts VALUES (?,?)",
                                       (identifier(source), stat.st_size))
            return since
        excluded = {os.getenv(key) for key in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CLAUDE_CODE_SESSION_ID")}
        for source, path, fmt in conversations():
            if fmt == "kata":
                with path.open("rb") as stream:
                    for line in stream:
                        if line.strip():
                            run = sources.object_of(json.loads(line)).get("run_id")
                            if run:
                                excluded.add("run/" + run)
                continue
            name = session_name(source)
            excluded.add(name)
            if path.suffix != ".zst":
                db.execute("INSERT OR IGNORE INTO earlier_transcripts VALUES (?,?)",
                           (identifier(source), path.stat().st_size))
            if not SESSION_UUID.fullmatch(name):
                try:
                    excluded.add(session_header(path, fmt)[0])
                except (ValueError, EOFError, zstd.ZstdError):
                    pass
        db.executemany("INSERT OR IGNORE INTO earlier_sessions VALUES (?)",
                       ((identifier(key),) for key in excluded if key))
        since = time.time()
        db.execute("INSERT INTO collection_start VALUES (1,?)", (since,))
        return since


def current_sessions(since, excluded, counts, work):
    candidates = []
    parents = {}
    for source, path, fmt in conversations():
        if fmt == "kata":
            candidates.append((source, path, fmt, ""))
            continue
        name = session_name(source)
        if identifier(name) in excluded:
            counts["before_enable"] += 1
            work.observe_old(source, path, fmt)
            continue
        try:
            session, parent, timestamp = session_header(path, fmt)
        except (ValueError, OSError, EOFError, zstd.ZstdError):
            yield source, path, fmt
            continue
        if timestamp is None:
            timestamp = path.stat().st_mtime
        if timestamp <= since or (session and identifier(session) in excluded):
            excluded.add(identifier(name))
            if session:
                excluded.add(identifier(session))
        if session and session != name and "/subagents/" not in source:
            parents[name] = session
        if parent:
            parents[session or name] = parent
        work.headers[source] = session or name, timestamp, parent
        candidates.append((source, path, fmt, name))
    while True:
        old = len(excluded)
        excluded.update(identifier(child) for child, parent in parents.items() if identifier(parent) in excluded)
        if len(excluded) == old:
            break
    for source, path, fmt, name in candidates:
        if name and (identifier(name) in excluded or
                     (source in work.headers and identifier(work.headers[source][0]) in excluded)):
            counts["before_enable"] += 1
            work.observe_old(source, path, fmt)
            continue
        yield source, path, fmt


def workspace(cwd):
    return next((p for p in (cwd, *cwd.parents) if checkout(p)), cwd)


@lru_cache(maxsize=4096)
def created(path, file_stamp):
    stat = path.stat()
    if hasattr(stat, "st_birthtime"):
        return stat.st_birthtime
    if not sys.platform.startswith("linux") or not shutil.which("stat"):
        return None
    value = subprocess.check_output(["stat", "--format=%w", "--", path], encoding="utf-8",
                                    stderr=subprocess.PIPE).strip()
    if value == "-":
        return None
    seconds, fraction = value.split(".")
    digits, zone = fraction.split()
    return datetime.fromisoformat(seconds + zone).timestamp() + int(digits) / 10 ** len(digits)


def new_material(path, start):
    if path.stat().st_mtime < start:
        return False
    birth = created(path, stamp(path))
    return birth is not None and birth >= start


def material_id(path):
    return sha256(os.fsencode(os.path.normcase(os.path.abspath(path)))).digest()


def configured_directories():
    try:
        return {cwd for cwd, _ in configured_roots()}
    except ERRORS:
        return set()


def workspace_digests(cwd, configured):
    root = workspace(cwd)
    for path in (cwd, *cwd.parents):
        if path == root:
            yield material_id(root)
            break
        if path in configured:
            yield material_id(path)


def private_memory(path):
    return ("agent-memory" in path.parts or path.is_relative_to(HOME / ".agent-shared/memory")
            or (IMPORT_SOURCE is not None and path.is_relative_to(IMPORT_SOURCE)))


def initial_workspaces():
    root = os.getenv("GHQ_ROOT")
    if not root:
        result = subprocess.run(["git", "config", "--global", "--path", "--get", "ghq.root"],
                                capture_output=True, encoding="utf-8", creationflags=NO_WINDOW)
        root = result.stdout.strip() or HOME / "dev/src"
    repos = set()
    if not private_memory(Path.cwd()):
        repos.add(workspace(Path.cwd()))
    for repo in Path(root).expanduser().glob("*/*/*"):
        if (not private_memory(repo) and repo.is_dir()
                and not any(p.is_symlink() for p in (repo, *repo.parents[:2]))):
            repos.add(repo)
    return repos


def record_paths(db, paths):
    db.executemany("INSERT OR IGNORE INTO earlier_materials VALUES (?)",
                   ((material_id(path),) for path in paths))


def register_workspace(db, root, *, include_custom=True):
    key = material_id(root)
    if not db.execute("INSERT OR IGNORE INTO workspace_baselines VALUES (?)", (key,)).rowcount:
        return
    record_paths(db, project_materials(root))
    if include_custom:
        for cwd, folder in configured_roots():
            if workspace(cwd) == root:
                record_paths(db, files(folder, omit={".git", "agent-memory"}))


def snapshot_materials(db):
    if db.execute("SELECT 1 FROM workspace_baselines LIMIT 1").fetchone():
        return
    for root in initial_workspaces():
        register_workspace(db, root, include_custom=False)
    for _, folder in NOTE_ROOTS:
        record_paths(db, files(folder))
    for _, folder in configured_roots():
        record_paths(db, files(folder, omit={".git", "agent-memory"}))
    db.execute("INSERT OR IGNORE INTO material_baseline VALUES (1)")


def initialize_materials(db):
    if not db.execute("SELECT 1 FROM workspace_baselines LIMIT 1").fetchone():
        with db:
            db.execute("BEGIN IMMEDIATE")
            snapshot_materials(db)
            db.execute("DELETE FROM collection_errors WHERE source='material-baseline'")


def snapshot_workspace(cwd: Path, database: Path | None = None):
    database = database or Path(os.getenv("AGENT_HISTORY_DB") or HOME / ".local/state/agent-memory/history.sqlite3")
    if not database.is_file() or not cwd.is_absolute() or not cwd.is_dir() or private_memory(cwd):
        return
    with closing(store.connect(database)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_start'").fetchone():
            return
        if enabled_since(db) is None:
            return
        root = workspace(cwd)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace_baselines'").fetchone():
            if db.execute("SELECT 1 FROM workspace_baselines WHERE digest=?", (material_id(root),)).fetchone():
                return
        else:
            db.executescript(SCHEMA)
        try:
            initialize_materials(db)
            with db:
                register_workspace(db, root)
        except ERRORS as error:
            record_error(db, "work", error)


@lru_cache(maxsize=256)
def archive_grew(path, file_stamp, before):
    remaining = before + 1
    with sources.open_transcript(path) as stream:
        while remaining:
            block = stream.read(min(remaining, 1024 * 1024))
            if not block:
                return False
            remaining -= len(block)
    return True


class Workspaces:
    def __init__(self, db, since, status):
        self.db = db
        self.since = since
        self.status = status
        self.headers = {}
        self.earlier = {key for key, in db.execute("SELECT digest FROM earlier_materials")}
        self.registered = {key for key, in db.execute("SELECT digest FROM workspace_baselines")}
        self.discovered = set()
        self.starts = dict(db.execute("SELECT id,started_at FROM sessions WHERE started_at>?", (since,)))
        self.paths = {}
        self.configured = configured_directories()
        self.roots = {}
        for key, digest in db.execute("SELECT id,digest FROM session_roots ORDER BY id,priority"):
            self.roots.setdefault(key, []).append(digest)
        self.projects = {}
        self.reopened = {}
        self.children = {child for child, in db.execute("SELECT child_id FROM session_parents")}
        self.activity = dict(db.execute("SELECT digest,last_activity FROM resumed_workspaces"))
        self.sizes = dict(db.execute("SELECT digest,size FROM earlier_transcripts"))
        self.missing_sizes = []
        self.running = set()
        self.claude_sessions = claude_sessions()
        self.old_files = []

    def resumed(self, cwd, updated):
        if not cwd or not cwd.is_absolute() or private_memory(cwd):
            return
        key = material_id(workspace(cwd))
        if updated > self.activity.get(key, self.since):
            self.activity[key] = updated
            if not self.status:
                with self.db:
                    self.db.execute("""
                        INSERT INTO resumed_workspaces VALUES (?,?)
                        ON CONFLICT(digest) DO UPDATE SET last_activity=max(last_activity,excluded.last_activity)
                    """, (key, updated))

    def pending(self, cwd):
        if cwd:
            self.running.add(workspace(cwd))

    def check_tools(self):
        for path, fmt in self.old_files:
            try:
                try:
                    pending = unfinished_tool(path, fmt, stamp(path))
                except (ValueError, RecursionError, TypeError):
                    pending = True
                if pending:
                    self.pending(directory(path, fmt, header_only=True))
            except (OSError, ValueError, RecursionError):
                continue

    def observe_old(self, source, path, fmt):
        try:
            stat = path.stat()
            key = identifier(source)
            before = self.sizes.get(key)
            if path.suffix == ".jsonl":
                if fmt != "claude" or self.claude_sessions is None or session_name(source) in self.claude_sessions:
                    self.old_files.append((path, fmt))
                if before is None:
                    self.missing_sizes.append((key, stat.st_size))
            if stat.st_mtime <= self.since:
                return
            if path.suffix == ".zst":
                if before is None or not archive_grew(path, stamp(path), before):
                    return
            elif before is not None and stat.st_size <= before:
                return
            self.resumed(directory(path, fmt, header_only=True), stat.st_mtime)
        except (ValueError, OSError, EOFError, zstd.ZstdError):
            return

    def match_roots(self):
        missing = self.roots.keys() - self.paths.keys()
        if not missing:
            return
        locations = set(self.paths.values()) | self.configured
        candidates = initial_workspaces() | locations | {workspace(cwd) for cwd in locations}
        by_digest = {material_id(path): path for path in candidates}
        for key in missing:
            for digest in self.roots[key]:
                if digest in by_digest:
                    self.paths[key] = by_digest[digest]
                    break

    def prepare(self):
        if not self.status:
            initialize_materials(self.db)
            self.earlier.update(key for key, in self.db.execute("SELECT digest FROM earlier_materials"))
            self.registered.update(key for key, in self.db.execute("SELECT digest FROM workspace_baselines"))
        if self.starts:
            self.check_tools()
        for key, cwd in self.paths.items():
            if key in self.starts:
                self.include(cwd, self.starts[key], key not in self.children)

    def include(self, cwd, start, primary):
        if private_memory(cwd):
            return
        root = workspace(cwd)
        key = material_id(root)
        if key not in self.registered:
            if self.status:
                return
            with self.db:
                register_workspace(self.db, root)
            self.registered.add(key)
            self.earlier.update(key for key, in self.db.execute("SELECT digest FROM earlier_materials"))
        self.projects[root] = min(self.projects.get(root, start), start)
        if root in self.running:
            self.resumed(root, start)
        elif primary and start > self.activity.get(key, self.since):
            self.reopened[root] = min(self.reopened.get(root, start), start)

    def register(self, key, cwd, start, parent):
        if not key or start <= self.since:
            return
        store.check_content({"key": key, "cwd": str(cwd or ""), "parent": parent or ""})
        new_session = key not in self.starts
        new_child = parent and key not in self.children and key != parent
        self.starts.setdefault(key, start)
        if new_child:
            self.children.add(key)
        if cwd and cwd.is_absolute() and not private_memory(cwd):
            self.paths[key] = cwd
        if self.status:
            return
        roots = list(workspace_digests(self.paths[key], self.configured)) if key in self.paths else []
        changed_root = roots and self.roots.get(key) != roots
        if not (new_session or new_child or changed_root):
            return
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO sessions VALUES (?,?)", (key, start))
            if new_child:
                self.db.execute("INSERT OR IGNORE INTO session_parents VALUES (?,?)", (key, parent))
            if changed_root:
                self.db.execute("DELETE FROM session_roots WHERE id=?", (key,))
                self.db.executemany("INSERT INTO session_roots VALUES (?,?,?)",
                                    ((key, n, digest) for n, digest in enumerate(roots)))
                self.roots[key] = roots

    def eligible(self, path, cwd):
        start = self.projects.get(workspace(cwd))
        return start is not None and self.new_file(path, start)

    def new_file(self, path, start):
        key = material_id(path)
        if key in self.earlier or key in self.discovered:
            return False
        if new_material(path, start):
            return True
        self.discovered.add(key)
        return False


def note(path, source, *, work, cwd=None, session=None, kind="note", relative=None):
    # ツールの出力は、文字の途中で切れて保存されることがある。
    lossy = kind == "tool" or path.suffix in (".diff", ".patch", ".interdiff")
    raw = path.read_bytes()
    if not lossy and b"\0" in raw[:8192]:
        return
    if lossy:
        text = raw.decode("utf-8", "backslashreplace")
    else:
        start = 0
        if path.suffix.lower() in (".md", ".txt", ".log", ".tsv"):
            while start < min(3, len(raw)) and 0x80 <= raw[start] < 0xC0:
                start += 1
        text = raw[:start].decode("utf-8", "backslashreplace") + raw[start:].decode("utf-8")
    metadata = {}
    if path.suffix == ".json":
        metadata = sources.object_of(json.loads(text))
    elif path.suffix == ".md" and text.startswith("---"):
        header = text.splitlines()
        if header[0] == "---" and "---" in header[1:]:
            for line in header[1:header.index("---", 1)]:
                key, _, value = line.partition(":")
                metadata[key] = value.strip().strip("'\"")
    location = metadata.get("cwd")
    if isinstance(location, str) and Path(location).is_absolute():
        if cwd and workspace(Path(location)) != workspace(cwd):
            return
        cwd = Path(location)
    for field in ("session_id", "sessionId", "parent_thread_id", "parentSessionId"):
        linked = sources.string_of(metadata.get(field))
        if linked:
            if linked not in work.starts or not new_material(path, work.starts[linked]):
                return
            session = session or linked
    if session:
        if session not in work.starts or not new_material(path, work.starts[session]):
            return
        linked = work.paths.get(session)
        if linked and cwd and workspace(linked) != workspace(cwd):
            return
        cwd = cwd or linked
    if (cwd and kind != "tool" and not work.eligible(path, cwd)) or (not cwd and not session):
        return
    if cwd and not session:
        root = workspace(cwd)
        if (work.activity.get(material_id(root), 0) >= work.projects[root]
                and not new_material(path, work.reopened.get(root, float("inf")))):
            return
    if work.status:
        yield True
        return
    project = project_for(cwd) if cwd else project_hash(session)
    if relative is not None:
        source = store.material_source(f"work/{project}/{relative}")
    if path.suffix in (".json", ".jsonl"):
        rows = text.splitlines() if path.suffix == ".jsonl" else [text]
        text = "\n".join(sources.json_body(sources.public_fields(obj)) for line in rows if line.strip()
                         and not sources.private_item(obj := json.loads(line)))
    digest = sha256(text.encode()).hexdigest()
    yield sources.entry(project, kind, source, "", text, (kind, source, digest))


def project_materials(repo):
    for name in ("docs/kata", "docs/superpowers", "doc/superpowers", "docs/plans", "docs/evidence",
                 ".handoff.md", ".claude/plans", ".codex/plans", ".agents/plans"):
        if not (repo / name).parent.is_symlink():
            yield from files(repo / name)
    notes = repo / "notes"
    if notes.is_symlink() or not notes.is_dir():
        return
    stages = [p for p in notes.glob("stage-*") if not p.is_symlink() and
              (p / "spec.md").is_file() and (p / "acceptance.md").is_file()]
    if stages:
        for folder in (notes, *stages):
            for path in folder.iterdir():
                if path.suffix in (".md", ".tsv") and path.is_file() and not path.is_symlink():
                    yield path
    for stage in stages:
        for name in ("review", "evidence"):
            for path in files(stage / name, omit={".git", "node_modules", "__pycache__"}):
                if path.suffix.lower() in (".md", ".tsv", ".txt", ".log", ".patch", ".diff", ".interdiff"):
                    yield path


def configured_roots():
    config = HOME / ".config/agent-memory/materials.json"
    if not config.exists():
        return
    entries = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(entries, list):
        raise ValueError
    for item in entries:
        cwd = Path(item["cwd"]).expanduser()
        root = Path(item["path"]).expanduser()
        if private_memory(cwd) or private_memory(root):
            continue
        if (not root.is_absolute() or not cwd.is_absolute() or root.is_symlink() or root == root.parent or root == HOME):
            raise ValueError
        yield cwd, root


def configured_label(cwd, root):
    return sha256(os.fsencode(cwd) + b"\0" + os.fsencode(root)).hexdigest()


def configured_materials(work):
    for cwd, root in configured_roots():
        if workspace(cwd) not in work.projects:
            continue
        if not cwd.is_dir() or not root.exists():
            raise ValueError
        label = configured_label(cwd, root)
        for path in files(root, omit={".git", "agent-memory"}):
            name = path.relative_to(root).as_posix() if path != root else path.name
            if work.eligible(path, cwd):
                yield f"custom/{label}/{name}", path, partial(note, cwd=cwd, work=work)


def binary_file(path):
    if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf", ".webm", ".wav", ".mp4", ".webp", ".zip"):
        return True
    if path.suffix.lower() in (".log", ".diff", ".patch", ".interdiff"):
        with path.open("rb") as stream:
            return b"\0" in stream.read(8192)
    return False


def tool_results(work):
    for path in (CLAUDE / "projects").glob("*/*/tool-results/*"):
        if path.is_file() and not any(p.is_symlink() for p in (path, *path.parents[:4])):
            session = path.parents[1].name
            if session in work.starts and work.new_file(path, work.starts[session]):
                read = partial(note, session=session, kind="tool", work=work)
                yield f"claude/{session}/tool-results/{path.name}", path, read


def materials(work):
    if not work.starts:
        return
    for label, root in NOTE_ROOTS:
        for path in files(root):
            if not work.new_file(path, min(work.starts.values())):
                continue
            session = path.stem if label == "kata-research" or path.stem in work.starts else None
            read = partial(note, session=session, work=work)
            yield f"{label}/{path.relative_to(root).as_posix()}", path, read
    for repo, started in sorted(work.projects.items()):
        for path in project_materials(repo):
            if work.new_file(path, started):
                relative = path.relative_to(repo).as_posix()
                yield "work/" + relative, path, partial(note, cwd=repo, relative=relative, work=work)


def message_id(source, kind):
    return identifier(kind + "\0" + source)


def work_stamp(relative, file_stamp):
    return identifier(relative + "\0" + file_stamp).hex()


def previous_materials(db, folders, roots):
    excluded = {key for key, in db.execute("SELECT digest FROM earlier_materials")}
    try:
        configured = {configured_label(cwd, path): workspace(cwd) for cwd, path in configured_roots()}
    except ERRORS:
        configured = {}
    for source, project, sequence, digest, one_owner in db.execute("""
        SELECT source,project,sequence,digest,min(project) OVER origin = max(project) OVER origin
        FROM events JOIN bodies ON body=number WHERE kind IN ('note','tool')
        AND source IN (SELECT source FROM collected_files WHERE accepted>0)
        WINDOW origin AS (PARTITION BY source) ORDER BY sequence
    """):
        places = roots.get(project, set())
        if source.startswith("work/"):
            _, owner, relative = source.split("/", 2)
            if owner == project:
                for root in folders:
                    path = root / relative
                    key = material_id(path)
                    if key not in excluded and not private_memory(path):
                        yield key + digest, sequence
        elif one_owner or (places and (not source.startswith("custom/") or
                                       configured.get(source.split("/", 2)[1]) in places)):
            yield identifier(source) + digest, sequence


def committed_end(rows, start):
    end = start
    size = 0
    for i in range(start, len(rows)):
        size += rows[i][1]
        if i + 1 - end >= 256 or size >= 1_000_000:
            end = i + 1
            size = 0
    return end


def previous_items(db):
    files = {name for name, in db.execute("SELECT source FROM collected_files WHERE accepted>0")}
    errors = {name for name, in db.execute("SELECT source FROM collection_errors")}
    if not files and not errors:
        return
    offsets = {source: (project, lines) for source, project, lines in
               db.execute("SELECT source,project,line_count FROM transcript_offsets")}
    folders = {Path(cwd): workspace(Path(cwd)) for cwd, in db.execute("SELECT DISTINCT cwd FROM session_workspaces")}
    roots = {}
    for cwd, folder in folders.items():
        roots.setdefault(project_hash(cwd), set()).add(folder)
    workspaces = {}
    for source, cwd in db.execute("SELECT source,cwd FROM session_sources JOIN session_workspaces ON session_id=id"):
        workspaces[source] = folders[Path(cwd)]
        if source in offsets:
            roots.setdefault(offsets[source][0], set()).add(workspaces[source])
    yield from previous_materials(db, set(folders.values()), roots)

    try:
        paths = {}
        if personal.active():
            with personal.connect() as memory:
                paths = personal.tree(memory, personal.current(memory))
    except (OSError, sqlite3.Error, ValueError):
        paths = {}
    known = roots.keys() | {Path(path).stem for path in paths if path.startswith("projects/") and path.endswith(".md")}
    interrupted = {}
    for sequence, project, location, kind, number, digest in db.execute("""
        SELECT sequence,project,source,kind,number,digest FROM events JOIN bodies ON body=number
        WHERE kind IN ('assistant','user','tool','unknown') ORDER BY sequence
    """):
        source, _, position = location.partition(":")
        if not position or source.startswith("kata/"):
            continue
        if source in files and (source == "opencode" or source.startswith("antigravity/")):
            yield message_id(location, kind), sequence
            continue
        line, _, item = position.partition(":")
        if not line.isdecimal() or not item.isdecimal():
            continue
        owner, lines = offsets.get(source, (None, 0))
        line = int(line)
        if owner == project and line <= lines:
            yield message_id(location, kind), sequence
        if source not in errors and (source in offsets or source not in files):
            continue
        if source not in workspaces:
            continue
        if project not in known and not re.fullmatch(r"repo-(?:[a-f0-9]{40}|[a-f0-9]{64})", project):
            continue
        version = message_id(location, kind) + digest, sequence
        if source not in errors:
            yield version
            continue
        size = len(next(store._rows(db, "e.sequence=?", (sequence,)))["body"])
        interrupted.setdefault((source, project), []).append(((line, int(item)), size, version))

    for (source, project), rows in interrupted.items():
        owner, lines = offsets.get(source, (None, 0))
        rows.sort()
        start = sum(position[0] <= lines for position, _, _ in rows) if owner == project else 0
        end = committed_end(rows, 0)
        if start:
            end = max(end, committed_end(rows, start))
        for _, _, version in rows[start:end]:
            yield version


def initialize_items(db):
    def tables():
        return {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    obsolete = {"session_workspaces", "session_sources", "transcript_directories", "checked_tools"}
    db.execute("PRAGMA secure_delete = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = tables()
        if "collected_items" not in existing:
            db.execute("""
                CREATE TABLE collected_items (
                    item BLOB PRIMARY KEY NOT NULL,
                    sequence INTEGER NOT NULL REFERENCES events(sequence)
                ) WITHOUT ROWID
            """)
            if "session_workspaces" in existing:
                db.executemany("INSERT OR IGNORE INTO collected_items VALUES (?,?)", previous_items(db))
        if "session_workspaces" in existing:
            configured = configured_directories()
            db.executemany("INSERT OR IGNORE INTO session_roots VALUES (?,?,?)", (
                (key, n, digest)
                for key, cwd in db.execute("SELECT id,cwd FROM session_workspaces JOIN sessions USING(id)")
                if Path(cwd).is_absolute() and not private_memory(Path(cwd))
                for n, digest in enumerate(workspace_digests(Path(cwd), configured))
            ))
        for table in sorted(obsolete & existing):
            db.execute(f"DROP TABLE {table}")
        for source, current in db.execute("""
            SELECT source, stamp FROM collected_files WHERE source GLOB 'work/*/*' AND (accepted OR skipped)
        """).fetchall():
            relative = source.split("/", 2)[2]
            db.execute("UPDATE OR IGNORE collected_files SET source=?, stamp=? WHERE source=?",
                       (store.material_source(source), work_stamp(relative, current), source))
        for table in ("collected_files", "collection_errors"):
            db.execute(f"""
                DELETE FROM {table} WHERE source GLOB 'work/*' OR source GLOB 'custom/*'
                OR source GLOB 'agent-notes/*' OR source GLOB 'claude/plans/*'
                OR source GLOB 'codex/plans/*' OR source GLOB 'kata-research/*'
                OR source GLOB 'claude/*/tool-results/*'
            """)


def put_collected(db, row, group, origin):
    if group == "kata":
        return store.put(db, row)
    if origin is not None:
        key = origin + sha256(row["body"].encode()).digest()
    else:
        key = message_id(row["source"], row["kind"])
    first = db.execute("""
        SELECT id, project FROM collected_items JOIN events USING(sequence) WHERE item=?
    """, (key,)).fetchone()
    if group == "extra" and row["kind"] == "tool":
        project = first[1] if first else row["project"]
        raw = memory_extra.record(project, "tool", row["source"], row["time"], row["body"])
        if next(store._rows(db, "e.id=?", (raw["id"],)), None) == raw:
            return False
        item = ({"status": "failed", "error": sources.short(row["body"], 300)}
                if row.get("failure") else sources.operation(row["body"]))
        row = dict(raw, body=sources.json_body(item))
        store.check_content(row)
        if first:
            return store.put(db, row)
    elif first:
        if origin is not None:
            return False
        event, project = first
        if group == "extra":
            row = memory_extra.record(project, row["kind"], row["source"], row["time"], row["body"])
        else:
            row = dict(row, id=event, project=project)
        return store.put(db, row)
    if group == "sessions":
        version = key + sha256(row["body"].encode()).digest()
        if db.execute("SELECT 1 FROM collected_items WHERE item=?", (version,)).fetchone():
            return False
    added = store.put(db, row)
    db.execute("INSERT INTO collected_items SELECT ?, sequence FROM events WHERE id=?", (key, row["id"]))
    return added


def operation_batch(rows):
    first = rows[0]
    operations = []
    for row in rows:
        _, line, position = row["source"].rsplit(":", 2)
        item = sources.operation(row["body"])
        item["at"] = [int(line), int(position)]
        if row["time"]:
            item["time"] = row["time"]
        operations.append(item)
    calls = Counter(item["call"] for item in operations if "call" in item)
    local = {}
    for item in operations:
        call = item.get("call")
        if calls[call] == 2:
            item["call"] = local.setdefault(call, len(local) + 1)
    return sources.entry(first["project"], "tool", first["source"], "",
                         sources.json_body({"operations": operations}), ("operations", first["source"]))


def save_operations(db, rows, final):
    while rows:
        first = rows[0]
        prior = next(store._rows(db, "e.sequence=(SELECT sequence FROM collected_items WHERE item=?)",
                                 (message_id(first["source"], "tool"),)), None)
        if prior:
            old = prior["body"]
            if old == first["body"]:
                del rows[0]
                continue
            count = len(sources.object_of(sources.decoded(old)).get("operations", []))
            if count > len(rows) and not final:
                return 0
            if not count or operation_batch(rows[:count])["body"] != old:
                raise ValueError("保存済みの操作と一致しません。取り込み元を確認してください。")
            del rows[:count]
            continue
        row = operation_batch(rows)
        store.check_content(row)
        rows.clear()
        return put_collected(db, row, "sessions", None)
    return 0


def save(db, rows, group, origin):
    operations = []

    def commit(batch, final=False):
        with db:
            db.execute("BEGIN IMMEDIATE")
            added = 0
            for row in batch:
                if group == "sessions" and row["kind"] == "tool":
                    operations.append(row)
                else:
                    if group == "tools" and len(row["body"]) > 300:
                        row = dict(row, body=sources.json_body(sources.operation(row["body"])))
                        store.check_content(row)
                    added += put_collected(db, row, group, origin)
            return added + save_operations(db, operations, final)

    added = accepted = skipped = 0
    batch = []
    size = 0
    for row in rows:
        try:
            store.check_content(row)
        except store.SensitiveRecord:
            skipped += 1
            continue
        batch.append(row)
        size += len(row["body"])
        if len(batch) >= 256 or size >= 1_000_000:
            added += commit(batch)
            accepted += len(batch)
            batch.clear()
            size = 0
    if batch or operations:
        added += commit(batch, final=True)
    return added, accepted + len(batch), skipped


def stamp(path):
    if path is None:
        return "live"
    stat = path.stat()
    value = f"{stat.st_dev}/{stat.st_ino}/{stat.st_size}/{stat.st_mtime_ns}/{stat.st_ctime_ns}"
    if path.suffix == ".db":
        try:
            value += "/" + stamp(path.with_name(path.name + "-wal"))
        except FileNotFoundError:
            pass
    return value


def kata_event(record, *, since, excluded):
    run = sources.string_of(record.get("run_id"))
    if not run:
        return
    related = ("run/" + run, "run/" + sources.string_of(record.get("parent_run_id")),
               sources.string_of(record.get("session_id")), sources.string_of(record.get("parent_session_id")))
    if record.get("recorded_at", float("inf")) <= since or any(identifier(key) in excluded for key in related):
        excluded.add(identifier("run/" + run))
        return
    yield 1, "unknown", sources.json_body(sources.public_fields(record))


def ingest(db, source, path, reader, current, counts, since, excluded, group, origin):
    cursor = None
    if isinstance(reader, str):
        if reader == "kata":
            projects = ("kata",)
        else:
            cwd = directory(path, reader)
            if cwd:
                store.check_content({"cwd": str(cwd)})
            projects = project_names(cwd) if cwd else (project_hash(source),)
        prior = db.execute("""
            SELECT byte_count, line_count, user_role, digest, accepted, skipped, project
            FROM transcript_offsets JOIN collected_files USING(source)
            WHERE source=?
        """, (source,)).fetchone()
        project = prior[6] if prior and prior[6] in projects else projects[0]
        store.check_content({"project": project})
        cursor = sources.TranscriptCursor(*prior[:4]) if prior else sources.TranscriptCursor()
        if reader == "kata":
            parse = partial(kata_event, since=since, excluded=excluded)
            rows = sources.transcript(path, project, source, reader, parse, cursor=cursor)
        else:
            rows = sources.read(path, project, source, reader, automatic=True, cursor=cursor)
    else:
        rows = reader(path, source)
    added, accepted, skipped = save(db, rows, "kata" if reader == "kata" else group, origin)
    counts.update(added=added, accepted=accepted, skipped=skipped)
    with db:
        if cursor and cursor.resumed:
            accepted += prior[4]
            skipped += prior[5]

        if origin is not None and not (accepted or skipped):
            db.execute("DELETE FROM collected_files WHERE source=?", (source,))
            db.execute("DELETE FROM collection_errors WHERE source=?", (source,))
            return
        db.execute("""
            INSERT INTO collected_files VALUES (?,?,?,?)
            ON CONFLICT(source) DO UPDATE SET stamp=excluded.stamp,
                accepted=excluded.accepted, skipped=excluded.skipped
        """, (source, current, accepted, skipped))
        if cursor and cursor.offset:
            db.execute("INSERT OR REPLACE INTO transcript_offsets VALUES (?,?,?,?,?,?)",
                       (source, project, cursor.offset, cursor.lines, cursor.user_role, cursor.digest))
        elif isinstance(reader, str):
            db.execute("DELETE FROM transcript_offsets WHERE source=?", (source,))
        db.execute("DELETE FROM collection_errors WHERE source=?", (source,))


def collect(db, since, *, status=False):
    bash.cache_clear()
    project_names.cache_clear()
    if not status:
        initialize_items(db)
    mode = material_state(db)
    previous = dict(db.execute("SELECT source,stamp FROM collected_files"))
    known = {value: name for name, value in previous.items() if name.startswith("material/")}
    labels = {}
    work = Workspaces(db, since, status)
    errors = dict(db.execute("SELECT source,error FROM collection_errors"))
    counts = Counter(added=0, accepted=0, skipped=0, failed=0, files=0, unchanged=0, excluded=0)
    counts["before_enable"] = 0
    earlier = {row[0] for row in db.execute("SELECT digest FROM earlier_sessions")}
    excluded = earlier.copy()
    last = time.monotonic()

    def failure(source, error):
        if status:
            errors[source] = type(error).__name__
            return
        record_error(db, source, error)
        counts["failed"] += 1

    try:
        for session in memory_extra.sessions(since, resumed=work.resumed, pending=work.pending):
            work.register(*session)
        if not status:
            with db:
                db.execute("DELETE FROM collection_errors WHERE source='workspaces'")
    except ERRORS as error:
        failure("workspaces", error)

    groups = [("sessions", partial(current_sessions, since, excluded, counts, work)),
              ("extra", partial(memory_extra.sources, since, project_for)), ("tools", partial(tool_results, work))]
    if mode == "active":
        groups.extend([("work", partial(materials, work)), ("custom", partial(configured_materials, work))])
    for group, generate in groups:
        try:
            if group == "tools":
                work.match_roots()
            if group == "work":
                work.prepare()
            for source, path, reader in generate():
                if not status and time.monotonic() - last >= 5:
                    print(json.dumps(counts), file=sys.stderr, flush=True)
                    last = time.monotonic()
                if store.SECRET.search(source.encode()):
                    counts["excluded"] += 1
                    continue
                counts["files"] += 1
                is_material = group in ("work", "custom", "tools")
                label = source
                try:
                    origin = None
                    if is_material:
                        origin = material_id(path) if label.startswith("work/") else identifier(label)
                        source = "material/" + origin.hex()
                    if source in work.headers:
                        session, started, parent = work.headers[source]
                        work.register(session, directory(path, reader), started, parent)
                    if ((group in ("work", "custom") or reader == "kata") and
                            (path.stat().st_mtime <= since or
                             (label.startswith("kata-research/") and identifier(path.stem) in excluded) or
                             (label.startswith("claude/") and identifier(session_name(label)) in excluded))):
                        counts["before_enable"] += 1
                        counts["files"] -= 1
                        continue
                    current = stamp(path)
                    if label.startswith("work/"):
                        relative = label.removeprefix("work/")
                        current = work_stamp(relative, current)
                        source = known.get(current, source)
                    if status and source in errors:
                        labels[source] = path.as_posix()
                    if (path or status) and previous.get(source) == current and source not in errors:
                        counts["unchanged"] += 1
                        continue
                    if path and binary_file(path):
                        counts["excluded"] += 1
                        counts["files"] -= 1
                        continue
                    if status:
                        if is_material and next(reader(path, source), None) is None:
                            counts["files"] -= 1
                        continue
                    ingest(db, source, path, reader, current, counts, since, excluded, group, origin)
                except ERRORS as error:
                    if status and is_material:
                        labels[source] = path.as_posix()
                    failure(source, error)
            if not status:
                with db:
                    db.execute("DELETE FROM collection_errors WHERE source=?", (group,))
        except ERRORS as error:
            failure(group, error)
    if status:
        accepted, skipped = db.execute("SELECT total(accepted), total(skipped) FROM collected_files").fetchone()
        errors = {f"{key} {labels[key]}" if key in labels else key: value for key, value in errors.items()}
        kinds = dict(db.execute("SELECT kind,count(*) FROM events GROUP BY kind"))
        return dict(enabled=True, since=since, materials=mode, before_enable=counts["before_enable"],
                    records=kinds, accepted=int(accepted), skipped=int(skipped), failed=len(errors), errors=errors,
                    files=counts["files"], excluded=counts["excluded"], pending=counts["files"] - counts["unchanged"])
    with db:
        db.executemany("INSERT OR IGNORE INTO earlier_transcripts VALUES (?,?)", work.missing_sizes)
        db.executemany("INSERT OR IGNORE INTO earlier_sessions VALUES (?)", ((key,) for key in excluded - earlier))
        db.executemany("INSERT OR IGNORE INTO earlier_materials VALUES (?)", ((key,) for key in work.discovered))
    return dict(counts, materials=mode)
