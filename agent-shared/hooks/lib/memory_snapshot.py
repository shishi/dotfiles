"""Read private memory at a fixed revision."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex
import sys

import personal_memory as personal

LIB = Path(__file__).resolve().parent
KEY = r"[a-z0-9][a-z0-9._-]*"
NAME = r"[A-Za-z0-9._-]+"
SCOPE = rf"(?:global|env:{NAME}|project:{NAME}(?:/env:{NAME})?)"
MARK = re.compile(rf"<!-- decision: ({KEY})(?: scope=({SCOPE}))? -->")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+")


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


def secret_pattern():
    pattern = (LIB / "memory-secret-pattern.ere").read_bytes().rstrip(b"\r\n")
    pattern = pattern.replace(b"[:alnum:]", b"a-zA-Z0-9").replace(b"[:space:]", rb"\s")
    if not pattern or re.search(rb"\[:[a-z]+:\]", pattern) or b"\n" in pattern:
        raise ValueError("秘密情報を検査する設定を確認してください。")
    try:
        return re.compile(pattern, re.I)
    except re.error as error:
        raise ValueError("秘密情報を検査する設定を確認してください。") from error


def sensitive(text):
    # LC_ALL=C の grep と同じく、UTF-8 のバイト数で行ごとに検査する。
    pattern = secret_pattern()
    return any(pattern.search(line) for line in text.encode().split(b"\n"))


def scan(body):
    if sensitive(body):
        raise ValueError("秘密情報の可能性または検査失敗のため、本文を出力・保存できません")


def decision_paths(index):
    links = set(re.findall(r"^- \[[^\]]+\]\(([^)]+\.md)\)", index, re.MULTILINE))
    links.add("CORE.md")
    return {path for path in links if path not in ("CONVENTIONS.md", "MEMORY.md")
            and not path.startswith(("archives/", "notebooks/"))}


def startup_paths(db, snapshot, project, paths):
    rows = db.execute(
        "SELECT DISTINCT path FROM decisions WHERE revision=? AND scope IN ('global',?)",
        (snapshot, file_scope(project) if project else "global"))
    return {path for path, in rows} | ({"CORE.md", project} & paths.keys())


def startup_content(bodies, project):
    scopes = {"global"}
    if project:
        scopes.add(file_scope(project))
    indexed = decision_paths(bodies["MEMORY.md"])
    sources = {path: body for path, body in bodies.items() if path in indexed}
    documents = {path: bodies[path] for path in ("CORE.md", project) if path in bodies}
    omitted = {}
    blocks = {}
    for entry in decisions(sources).values():
        if entry.scope in scopes:
            blocks.setdefault(entry.path, []).append(f"［{entry.scope} / {entry.key}］\n{entry.value}")
        elif entry.path in documents:
            omitted.setdefault(entry.path, set()).update(range(entry.start, entry.end))
    for path, indices in omitted.items():
        lines = documents[path].splitlines(keepends=True)
        documents[path] = "".join(line for i, line in enumerate(lines) if i not in indices)
    rules = {path: "## 決定の抜粋 (" + path + ")\n" + "\n".join(items) for path, items in blocks.items()}
    return documents, rules, omitted


def pinned_command(snapshot, *args, powershell=False):
    if powershell:
        def quote(arg):
            return arg if re.fullmatch(r"[a-zA-Z0-9_./-]+", arg) else "'" + arg.replace("'", "''") + "'"

        script = Path(__file__).resolve().as_posix()
        return "& " + " ".join(map(quote, [Path(sys.executable).as_posix(), "-B", script, snapshot, *args]))
    return shlex.join([sys.executable, "-B", str(Path(__file__).resolve()), snapshot, *args])


if __name__ == "__main__":
    snapshot, *args = sys.argv[1:]
    with personal.connect() as db:
        if args[:1] == ["--rules"] and len(args) <= 2:
            project = args[1] if len(args) == 2 else ""
            paths = startup_paths(db, snapshot, project, personal.tree(db, snapshot))
            bodies = personal.read(db, snapshot, sorted(paths | {"MEMORY.md"}))
            scan("\n".join([*bodies, *bodies.values()]))
            _, rules, _ = startup_content(bodies, project)
            text = "\n".join(rules.values()) + "\n"
        else:
            path, = args
            text = personal.read(db, snapshot, [path])[path]
    scan(text)
    sys.stdout.buffer.write(text.encode())
