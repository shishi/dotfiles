#!/usr/bin/env python3
"""List committed case sections and track reviewed memory and guidance changes."""

import argparse
from collections import Counter
import hashlib
import json
import errno
import stat
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

BIN = Path(__file__).resolve().parent
LIB = BIN.parent / "hooks/lib"
sys.path.insert(0, str(LIB))
import personal_memory as personal
from git_bash import tool
from memory_snapshot import FENCE, revision, block_end, git, marker_lines, read_bodies, resolve_repo

CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "agent-memory-cases"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def tree(repo, rev):
    files = {}
    for row in git(repo, "ls-tree", "-rz", rev).split("\0"):
        if row:
            header, path = row.split("\t", 1)
            mode, _, oid = header.split()
            if mode in ("100644", "100755"):
                if "\n" in path or "\r" in path:
                    raise ValueError("Unsupported newline in repository path")
                files[path] = oid
    return files


def guidance(path):
    p = Path(path)
    return (p.name in ("AGENTS.md", "CLAUDE.md") or
            p.parts[0] in ("codex", "claude") and len(p.parts) > 1 and
            p.parts[1] in ("skills", "agents", "hooks", "hooks.json", "settings.json", "config.toml") or
            path.startswith(("agent-shared/hooks/", "agent-shared/bin/memory-")))


def screen(value, flags):
    pattern = (LIB / "memory-secret-pattern.ere").read_text().strip()
    if not pattern:
        raise ValueError("Missing secret screening pattern")
    result = subprocess.run([tool("grep"), flags, "--", pattern], input=value.encode(), stdout=subprocess.PIPE,
                            env={**os.environ, "LC_ALL": "C"})
    if result.returncode not in (0, 1):
        raise ValueError("Secret screening failed")
    return result


def check_text(value):
    if screen(value, "-Eiq").returncode == 0:
        raise ValueError("Secret screening blocked the memory audit. No excerpts or candidate paths emitted.")


def safe_guidance_names(guide):
    allowed = set(screen("\n".join(guide), "-Eiv").stdout.decode().split("\n"))
    return {p if p in allowed else "[withheld] " + digest(p.encode()): oid for p, oid in guide.items()}


def case_areas(body):
    lines = body.splitlines(keepends=True)
    metadata = re.match(r"\A---\r?\n.*?\r?\n---(?:\r?\n|$)", body, re.S)
    start = body[:metadata.end()].count("\n") if metadata else 0
    markers = dict(marker_lines(lines))
    decisions = set()
    for idx in markers:
        decisions.update(range(idx, block_end(lines, idx + 1)))
    headings = []
    fence = None
    for idx in range(start, len(lines)):
        line = lines[idx]
        delimiter = FENCE.match(line)
        if delimiter:
            mark, rest = delimiter.groups()
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not rest.strip():
                fence = None
        elif not fence and re.match(r"^#{1,6}\s", line):
            headings.append(idx)
    boundaries = sorted({start, *headings, len(lines)})
    for left, right in zip(boundaries, boundaries[1:]):
        observations = [idx for idx in range(left, right) if idx not in decisions
                        and idx not in headings and lines[idx].strip()]
        if observations:
            heading = lines[left].lstrip("#").strip() if left in headings else ""
            yield dict(heading=heading, lines=[left + 1, right],
                       excerpt=lines[observations[0]].strip()[:120])


def catalog(repo, snapshot, files, previous):
    bodies = read_bodies(repo, snapshot, files)
    check_text("\n".join(bodies.values()))
    sections = []
    for path, body in bodies.items():
        old_sections = Counter()
        if path in previous:
            try:
                if personal.active():
                    with personal.connect() as db:
                        old = personal.body(db, previous[path])
                else:
                    old = git(repo, "cat-file", "blob", previous[path])
            except subprocess.CalledProcessError:
                old = ""
            old_lines = old.splitlines(keepends=True)
            for section in case_areas(old):
                first, last = section["lines"]
                old_sections["".join(old_lines[first - 1:last])] += 1
        lines = body.splitlines(keepends=True)
        for section in case_areas(body):
            first, last = section["lines"]
            passage = "".join(lines[first - 1:last])
            if old_sections[passage]:
                old_sections[passage] -= 1
            else:
                sections.append(dict(path=path, **section))
    return sections


def output(**values):
    print(json.dumps(values, ensure_ascii=False, indent=2))


def connect_cache(name):
    def open_database(directory):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or (os.name == "posix" and
                (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            raise ValueError("Case cache directory must be private and owned by the current user")
        database = directory / (name + ".sqlite3")
        if database.is_symlink():
            raise ValueError("Case cache database must not be a symbolic link")
        if not os.access(directory, os.W_OK) or (database.exists() and not os.access(database, os.W_OK)):
            raise PermissionError(errno.EACCES, "Case cache is read-only")
        connection = sqlite3.connect(database, timeout=90)
        try:
            connection.execute("begin immediate")
            connection.rollback()
        except BaseException:
            connection.close()
            raise
        return connection

    try:
        return open_database(CACHE), "user"
    except (PermissionError, OSError, sqlite3.OperationalError) as exc:
        if isinstance(exc, OSError) and exc.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
            raise
        if isinstance(exc, sqlite3.OperationalError) and getattr(exc, "sqlite_errorname", "") not in (
                "SQLITE_CANTOPEN", "SQLITE_READONLY", "SQLITE_READONLY_DIRECTORY"):
            raise
        identity = str(os.getuid()) if os.name == "posix" else digest(str(Path.home()).encode())[:16]
        fallback = Path(tempfile.gettempdir()) / ("agent-memory-cases-" + identity)
        return open_database(fallback), "temporary"


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--guidance-repo", type=Path, default=BIN.parent.parent,
                        help="Compare committed guidance in this dotfiles checkout")
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit")
    audit.add_argument("--full", action="store_true", help="List all case sections even after acknowledgement")
    commands.add_parser("ack").add_argument("fingerprint")
    args = parser.parse_args()
    repo = (args.repo or Path(resolve_repo())).resolve()
    snapshot = revision(repo)
    if personal.active():
        repo = personal.DATABASE
        with personal.connect() as db:
            all_files = personal.tree(db, snapshot)
    else:
        all_files = tree(repo, snapshot)
    files = {p: oid for p, oid in all_files.items() if p.endswith(".md") and p not in {"MEMORY.md", "CONVENTIONS.md"}
             and ("/" not in p or p.startswith("projects/"))}
    check_text("\n".join(files))
    guide = {p: oid for p, oid in tree(args.guidance_repo, "HEAD").items() if guidance(p)}
    for p in ("MEMORY.md", "CONVENTIONS.md"):
        if p in all_files:
            guide["memory/" + p] = all_files[p]
    guide = safe_guidance_names(guide)
    version = digest(b"".join(p.read_bytes() for p in
                              (Path(__file__), LIB / "memory-secret-pattern.ere", LIB / "memory_snapshot.py")))
    manifest = dict(version=version, files=files, guidance=guide)
    name = digest((str(repo) + "\0" + str(args.guidance_repo.resolve())).encode())
    connection, cache_location = connect_cache(name)
    with connection as db:
        db.execute("create table if not exists state(key text primary key, value text)")
        prior = dict(db.execute("select key,value from state"))
        baseline = json.loads(prior.get("baseline", "{}"))
        encoded = json.dumps(manifest, sort_keys=True).encode()
        fingerprint = digest(encoded)
        if args.command == "ack":
            if args.fingerprint != fingerprint or prior.get("offered") != fingerprint:
                raise ValueError("Audit fingerprint is stale or has not been offered. Run audit again.")
            db.execute("insert or replace into state values('baseline',?)", (encoded.decode(),))
            output(acknowledged=fingerprint)
            return
        old_docs = baseline.get("files", {})
        removed = sorted(old_docs.keys() - files.keys())
        changed = sorted(p for p in files if files[p] != old_docs.get(p))
        old_guide = baseline.get("guidance", {})
        guide_changes = sorted(p for p in guide.keys() | old_guide.keys() if guide.get(p) != old_guide.get(p))
        if not args.full and baseline == manifest:
            output(status="unchanged", cache=cache_location, fingerprint=fingerprint, snapshot=snapshot,
                   documents=len(files), catalog=[])
            return
        check_text("\n".join(removed))
        guide_changes = sorted(safe_guidance_names(dict.fromkeys(guide_changes)))
        full_catalog = args.full or bool(guide_changes) or baseline.get("version") != version
        sections = catalog(repo, snapshot, files if full_catalog else changed, {} if full_catalog else old_docs)
        index = read_bodies(repo, snapshot, ["MEMORY.md"])["MEMORY.md"] if "MEMORY.md" in all_files else ""
        indexed = set(re.findall(r"^[-*] \[[^\]]+\]\(([^)]+)\)", index, re.MULTILINE))
        db.execute("insert or replace into state values('offered',?)", (fingerprint,))
        output(status="review", cache=cache_location, fingerprint=fingerprint, snapshot=snapshot,
               documents=len(files), changed=changed, removed=removed, guidance_changed=guide_changes,
               catalog=sections, unindexed=sorted(files.keys() - indexed))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (ValueError, OSError, ImportError, sqlite3.Error, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
