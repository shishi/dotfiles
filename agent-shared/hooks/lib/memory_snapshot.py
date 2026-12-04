"""Read private memory at an immutable Git revision."""

import os
from pathlib import Path
import re
import shutil
import subprocess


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


def resolve_repo():
    resolver = Path(__file__).resolve().parents[2] / "bin/resolve-memory-dir.sh"
    repo = subprocess.check_output([BASH, resolver], encoding="utf-8").rstrip("\r\n")
    if os.name == "nt":
        repo = subprocess.check_output(["cygpath", "-am", repo], encoding="utf-8").rstrip("\r\n")
    return repo


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], stderr=subprocess.PIPE).decode("utf-8")


def read_bodies(repo, snapshot, paths):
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
