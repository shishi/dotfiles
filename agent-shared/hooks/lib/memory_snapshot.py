"""Read private memory at a fixed revision."""

from dataclasses import dataclass
import hashlib
from functools import cache
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

import personal_memory as personal

LIB = Path(__file__).resolve().parent
KEY = r"[a-z0-9][a-z0-9._-]*"
NAME = r"[A-Za-z0-9._-]+"
SCOPE = rf"(?:global|env:{NAME}|project:{NAME}(?:/env:{NAME})?)"
MARK = re.compile(rf"<!-- decision: ({KEY})(?: scope=({SCOPE}))? -->")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
# Windows の CreateProcess は PATH より System32 の bash.exe(WSL)を先に選ぶ。
BASH = shutil.which("bash") or "bash"


def block_end(lines, start):
    end = start
    while end < len(lines):
        line = lines[end].rstrip("\r\n")
        if not line.strip() or line.startswith(("#", "<!--", ">")) or FENCE.match(line):
            break
        if end == start and line.startswith(("    ", "\t")):
            break
        if end > start and ITEM.match(line):
            break
        end += 1
    return end


def marker_lines(lines):
    fence = None
    for idx, line in enumerate(lines):
        delimiter = FENCE.match(line)
        if delimiter:
            mark, rest = delimiter.groups()
            if fence is None:
                fence = mark
            elif fence[0] == mark[0] and len(mark) >= len(fence) and not rest.strip():
                fence = None
        elif not fence and "decision" in line and re.match(r"^ {0,3}<!--\s*decision\s*:", line):
            yield idx, MARK.fullmatch(line.rstrip("\r\n"))


def file_scope(path):
    return "project:" + Path(path).stem if path.startswith("projects/") else "global"


def visible_body(body, path, source=None):
    if "<!-- decision:" not in body:
        return body
    lines = body.splitlines(keepends=True)
    markers = [(idx, match) for idx, match in marker_lines(lines) if match]
    document_markers = markers if source is None else marker_lines(source.splitlines())
    scoped_keys = {match[1] for _, match in document_markers if match and match[2]}
    for idx, marker in markers:
        scope = marker[2] or (file_scope(path) if marker[1] in scoped_keys else None)
        lines[idx] = f"［{scope}］\n" if scope else ""
    return "".join(lines)


def scope_order(scope):
    project, separator, environment = scope.partition("/")
    if separator:
        return ["global", environment, project, scope]
    return ["global"] if scope == "global" else ["global", scope]


@dataclass(frozen=True)
class Decision:
    scope: str
    key: str
    path: str
    start: int
    end: int
    value: str


def decisions(bodies):
    entries = {}
    for path, body in bodies.items():
        lines = body.splitlines(keepends=True)
        for idx, marker in marker_lines(lines):
            end = block_end(lines, idx + 1)
            if not marker or end == idx + 1:
                raise ValueError(f"決定の記法または本文を確認してください ({path}:{idx + 1})")
            key, scope = marker.groups()
            default = file_scope(path)
            if default != "global" and scope and default not in scope_order(scope):
                raise ValueError(f"プロジェクトと適用範囲が一致しません ({path}:{idx + 1})")
            scope = scope or default
            old = entries.get((scope, key))
            if old:
                raise ValueError(f"決定の識別子が重複しています ({old.path}:{old.start + 1}, {path}:{idx + 1})")
            entries[scope, key] = Decision(scope, key, path, idx, end,
                                            "".join(lines[idx + 1:end]).rstrip("\r\n"))
    return entries


@cache
def grep_command():
    if os.name == "nt" and not shutil.which("grep"):
        shell = subprocess.check_output(["git", "var", "GIT_SHELL_PATH"], encoding="utf-8").strip()
        return Path(shell).with_name("grep.exe")
    return "grep"


def scan(body):
    pattern = (LIB / "memory-secret-pattern.ere").read_text().rstrip("\n")
    if not pattern:
        raise ValueError("秘密情報を検査する設定が空です")
    result = subprocess.run([grep_command(), "-Eiq", "--", pattern], input=body.encode(),
                            env={**os.environ, "LC_ALL": "C"})
    if result.returncode != 1:
        raise ValueError("秘密情報の可能性または検査失敗のため、本文を出力・保存できません")


def decision_paths(index):
    links = set(re.findall(r"^- \[[^\]]+\]\(([^)]+\.md)\)", index, re.MULTILINE))
    links.add("CORE.md")
    return {path for path in links if path not in ("CONVENTIONS.md", "MEMORY.md")
            and not path.startswith("archives/")}


def revision(repo):
    if personal.active():
        with personal.connect() as db:
            return personal.current(db)
    return git(repo, "rev-parse", "--verify", "main^{commit}").strip()


def resolve_repo():
    if personal.active():
        return str(personal.DATABASE)
    resolver = Path(__file__).resolve().parents[2] / "bin/resolve-memory-dir.sh"
    repo = subprocess.check_output([BASH, resolver], encoding="utf-8").rstrip("\r\n")
    if os.name == "nt":
        repo = subprocess.check_output(["cygpath", "-am", repo], encoding="utf-8").rstrip("\r\n")
    return repo


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], stderr=subprocess.PIPE).decode("utf-8")


def git_bodies(repo, snapshot, paths):
    """Return what `git show snapshot:path` prints for each path.

    Starting a git process costs tens of milliseconds on Windows, so blobs are read through
    one cat-file batch instead of one git show per file. Anything that is not a blob falls
    back to git show, so its output or failure stays the same.
    """
    batch = subprocess.run(["git", "-C", repo, "cat-file", "--batch"],
                           input="".join(f"{snapshot}:{path}\n" for path in paths).encode("utf-8"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
    bodies = {}
    offset = 0
    for path in paths:
        end = batch.index(b"\n", offset)
        # "<oid> <type> <size>" is followed by the content; a missing object has no content.
        header = batch[offset:end].rsplit(b" ", 2)
        offset = end + 1
        if len(header) == 3 and header[2].isdigit():
            start, offset = offset, offset + int(header[2]) + 1
            if offset > len(batch):
                raise ValueError(f"記憶 snapshot の読み取りが途中で切れました: {path}")
            if header[1] == b"blob":
                bodies[path] = batch[start:offset - 1].decode("utf-8")
                continue
        bodies[path] = git(repo, "show", f"{snapshot}:{path}")
    return bodies


STATE = personal.STATE


def active_paths(repo):
    name = hashlib.sha256(os.fsencode(Path(repo).resolve())).hexdigest()
    return STATE / "active" / name, STATE / "active" / (name + ".sqlite3")


def sqlite_bodies(database, repo, snapshot, paths):
    import sqlite3
    from compression import zstd
    from contextlib import closing

    with closing(sqlite3.connect(database.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        rows = db.execute("""
            SELECT e.source, b.compressed FROM events e JOIN bodies b ON b.number=e.body
            WHERE e.project='legacy' AND e.kind='memory'
        """)
        wanted = set(paths)
        bodies = {}
        for source, compressed in rows:
            revision, _, path = source.partition(":")
            if revision != snapshot:
                return None
            if path in wanted:
                bodies[path] = zstd.decompress(compressed)
    tree = git(repo, "ls-tree", "-rz", snapshot)
    objects = {name: info.split()[-1] for info, name in
               (entry.split("\t", 1) for entry in tree.split("\0") if entry)}
    for path in wanted:
        data = bodies[path]
        oid = objects[path]
        header = f"blob {len(data)}\0".encode()
        if hashlib.new("sha1" if len(oid) == 40 else "sha256", header + data).hexdigest() != oid:
            raise ValueError("記憶の本文が確定版と一致しません。")
    return {path: bodies[path].decode() for path in paths}


def refresh(repo):
    cli = Path(__file__).resolve().parents[2] / "bin/memory-sqlite"
    subprocess.run([sys.executable, cli, "refresh", repo], check=True, stdout=subprocess.DEVNULL)


def pinned_command(repo, snapshot, path):
    if personal.active() or active_paths(repo)[0].is_file():
        return shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), repo, snapshot, path])
    return shlex.join(["git", "-C", repo, "show", f"{snapshot}:{path}"])


def read_bodies(repo, snapshot, paths):
    if personal.active():
        with personal.connect() as db:
            return personal.read(db, snapshot, paths)
    marker, database = active_paths(repo)
    if marker.is_file():
        try:
            bodies = sqlite_bodies(database, repo, snapshot, paths)
            if bodies is None and git(repo, "rev-parse", "main").strip() == snapshot:
                rejected = database.with_suffix(".rejected")
                if rejected.is_file() and rejected.read_text(encoding="ascii") == snapshot:
                    print("秘密情報の疑いで SQLite に移せなかった版です。Git の確定版を検査して読みます。", file=sys.stderr)
                    return git_bodies(repo, snapshot, paths)
                refresh(repo)
                bodies = sqlite_bodies(database, repo, snapshot, paths)
            if bodies is not None:
                return bodies
        except Exception as exc:
            print(f"SQLite から取得できないため Git の確定版を読みます ({type(exc).__name__})。", file=sys.stderr)
    return git_bodies(repo, snapshot, paths)


if __name__ == "__main__":
    if sys.argv[1] == "--refresh":
        if active_paths(sys.argv[2])[0].is_file():
            refresh(sys.argv[2])
    elif sys.argv[1] == "--command":
        print(pinned_command(*sys.argv[2:]))
    else:
        repo, snapshot, path = sys.argv[1:]
        sys.stdout.buffer.write(read_bodies(repo, snapshot, [path])[path].encode())
