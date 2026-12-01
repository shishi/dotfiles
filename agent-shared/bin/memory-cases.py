#!/usr/bin/env python3
"""Search committed memories by meaning with a local multilingual sentence encoder."""

import argparse
import hashlib
import json
import errno
import stat
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request

BIN = Path(__file__).resolve().parent
LIB = BIN.parent / "hooks/lib"
sys.path.insert(0, str(LIB))
from memory_snapshot import FENCE, block_end, git, marker_lines, read_bodies, resolve_repo

REV = "2c4055b12046f11709e9df2c122e59ffbdc2f900"
URL = f"https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/{REV}"
ASSETS = {
    "onnx/model_quantized.onnx": "66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc",
    "tokenizer.json": "b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441",  # gitleaks:allow
}
DATA = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "agent-memory-cases"
MODEL = DATA / REV
PYTHON = DATA / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "agent-memory-cases"


def digest(value):
    return hashlib.sha256(value).hexdigest()


def setup():
    MODEL.mkdir(mode=0o700, parents=True, exist_ok=True)
    subprocess.run(["uv", "venv", "--allow-existing", "--python", ">=3.12,<3.15", DATA / "venv"], check=True)
    subprocess.run(["uv", "pip", "install", "--python", PYTHON, "onnxruntime==1.32.0",
                    "tokenizers==0.23.3", "numpy==2.5.5"], check=True)
    for source, expected in ASSETS.items():
        dest = MODEL / Path(source).name
        if dest.exists() and digest_file(dest) == expected:
            continue
        with tempfile.NamedTemporaryFile(dir=MODEL, delete=False) as stream:
            tmp = Path(stream.name)
        try:
            with urllib.request.urlopen(f"{URL}/{source}") as response, tmp.open("wb") as stream:
                shutil.copyfileobj(response, stream)
            if digest_file(tmp) != expected:
                raise ValueError(f"Model file checksum mismatch: {dest.name}")
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)
    print("Local model installed.")


def digest_file(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def start_runtime():
    if Path(sys.prefix) == PYTHON.parent.parent:
        return
    if not PYTHON.exists() or any(not (MODEL / Path(f).name).exists() for f in ASSETS):
        raise ValueError("Local semantic model unavailable. Run memory-cases.py setup first.")
    env = os.environ.copy()
    if env.get("NIX_LD_LIBRARY_PATH"):
        env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [env.get("LD_LIBRARY_PATH"), env["NIX_LD_LIBRARY_PATH"]]))
    os.execve(PYTHON, [str(PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]], env)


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


def check_text(value):
    pattern = (LIB / "memory-secret-pattern.ere").read_text().strip()
    if not pattern:
        raise ValueError("Missing secret screening pattern")
    code = subprocess.run(["grep", "-Eiq", "--", pattern], input=value.encode(),
                          env={**os.environ, "LC_ALL": "C"}).returncode
    if code != 1:
        raise ValueError("Secret screening blocked case search. No excerpts or candidate paths emitted.")


class Encoder:
    def __init__(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        ort.disable_telemetry_events()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.runtime = ort.InferenceSession(str(MODEL / "model_quantized.onnx"), options,
                                           providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=128, stride=24)

    def encode(self, text):
        import numpy as np
        encoded = self.tokenizer.encode(text)
        spans, vectors = [], []
        for window in [encoded, *encoded.overflowing]:
            ids = np.array([window.ids], dtype=np.int64)
            inputs = {"input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)}
            vector = self.runtime.run(None, inputs)[0][0].mean(axis=0)
            vectors.append(vector / max(np.linalg.norm(vector), 1e-12))
            offsets = [pair for pair in window.offsets if pair != (0, 0)]
            spans.append((text.count("\n", 0, offsets[0][0]) + 1,
                          text.count("\n", 0, offsets[-1][1]) + 1) if offsets else (1, 1))
        return spans, np.array(vectors, dtype=np.float32)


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
        if not observations:
            continue
        if left in headings:
            portions = [(left, right)]
        else:
            portions = []
            first = left
            for idx in observations:
                if idx + 1 < right and not lines[idx + 1].strip():
                    portions.append((first, idx + 1))
                    first = idx + 1
            if any(idx >= first for idx in observations):
                portions.append((first, right))
        for first, end in portions:
            while first < end and not lines[first].strip():
                first += 1
            while end > first and not lines[end - 1].strip():
                end -= 1
            prose = "".join("\n" if idx in markers else lines[idx] for idx in range(first, end))
            yield first + 1, end, prose


def load_vectors(db, repo, snapshot, files, encoder, version):
    import numpy as np
    rows = {key: (json.loads(spans), vectors) for key, spans, vectors in
            db.execute("select oid, spans, vectors from embeddings where version=?", (version,))}
    keys = files
    missing = [p for p, key in keys.items() if key not in rows]
    bodies = read_bodies(repo, snapshot, missing) if missing else {}
    for path, body in bodies.items():
        key = keys[path]
        if key in rows:
            continue
        check_text(body)
        data, vectors = [], []
        for first, last, prose in case_areas(body):
            spans, block = encoder.encode(prose)
            data.extend((first, last, a + first - 1, b + first - 1) for a, b in spans)
            vectors.append(block.tobytes())
        rows[key] = (data, b"".join(vectors))
        db.execute("insert or replace into embeddings values(?,?,?,?)", (version, key, json.dumps(data), rows[key][1]))
    locations, blocks = [], []
    for path, key in keys.items():
        spans, vectors = rows[key]
        if spans:
            locations.extend((path, *row) for row in spans)
            blocks.append(np.frombuffer(vectors, dtype=np.float32).reshape(len(spans), -1))
    return locations, np.concatenate(blocks) if blocks else np.empty((0, 384), dtype=np.float32)


def nearest(query, matrix, locations, limit, omit=None):
    if not locations:
        return []
    scores = (query @ matrix.T).max(axis=0)
    best = {}
    for (path, first, last, a, b), score in zip(locations, scores):
        case = (path, first, last)
        if case != omit and (case not in best or score > best[case]["score"]):
            best[case] = dict(path=path, lines=[a, b], case_lines=[first, last], score=float(score))
    return sorted(best.values(), key=lambda row: (-row["score"], row["path"], row["lines"]))[:limit]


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
    commands.add_parser("setup", help="Install public inference dependencies and the pinned model")
    search = commands.add_parser("search")
    search.add_argument("query")
    audit = commands.add_parser("audit")
    audit.add_argument("--full", action="store_true")
    audit.add_argument("--min-score", type=float, default=0.31,
                       help="Nominate cosine scores >= this threshold (default 0.31); use -1 for raw rankings")
    for cmd in (search, audit):
        cmd.add_argument("--limit", type=int, default=3, help="Candidate passages per case (default 3); use 0 for all")
    commands.add_parser("ack").add_argument("fingerprint")
    args = parser.parse_args()
    if args.command == "setup":
        setup()
        return
    if args.command == "audit" and not -1 <= args.min_score <= 1:
        parser.error("--min-score must be between -1 and 1")
    if getattr(args, "limit", 0) < 0:
        parser.error("--limit must be nonnegative")
    if args.command == "search":
        if not args.query.strip():
            parser.error("query must contain text")
        check_text(args.query)
    repo = (args.repo or Path(resolve_repo())).resolve()
    snapshot = git(repo, "rev-parse", "--verify", "main^{commit}").strip()
    all_files = tree(repo, snapshot)
    files = {p: oid for p, oid in all_files.items() if p.endswith(".md") and p not in {"MEMORY.md", "CONVENTIONS.md"}
             and ("/" not in p or p.startswith("projects/"))}
    check_text("\n".join(files))
    guide = {p: oid for p, oid in tree(args.guidance_repo, "HEAD").items() if guidance(p)}
    for p in ("MEMORY.md", "CONVENTIONS.md"):
        if p in all_files:
            guide["memory/" + p] = all_files[p]
    version = digest((digest_file(Path(__file__)) + digest_file(LIB / "memory-secret-pattern.ere") + digest_file(LIB / "memory_snapshot.py") + REV).encode())
    manifest = dict(version=version, files=files, guidance=guide)
    name = digest((str(repo) + "\0" + str(args.guidance_repo.resolve())).encode())
    connection, cache_location = connect_cache(name)
    with connection as db:
        db.execute("create table if not exists state(key text primary key, value text)")
        db.execute("create table if not exists embeddings(version text, oid text, spans text, vectors blob, primary key(version,oid))")
        prior = dict(db.execute("select key,value from state"))
        baseline = json.loads(prior.get("baseline", "{}"))
        if args.command == "audit":
            manifest["criteria"] = {"min_score": args.min_score, "limit": args.limit}
        if args.command == "ack":
            manifest["criteria"] = json.loads(prior.get("offered_criteria", "null"))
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
        if args.command == "audit" and not args.full and baseline == manifest:
            output(status="unchanged", cache=cache_location, fingerprint=fingerprint, snapshot=snapshot, documents=len(files), candidates={})
            return
        start_runtime()
        encoder = Encoder()
        locations, matrix = load_vectors(db, repo, snapshot, files, encoder, version)
        limit = args.limit or None
        if args.command == "search":
            _, query = encoder.encode(args.query)
            output(cache=cache_location, snapshot=snapshot, documents=len(files), candidates=nearest(query, matrix, locations, limit))
            return
        targets = sorted(files) if (args.full or removed or guide_changes or baseline.get("version") != version
                                    or baseline.get("criteria") != manifest["criteria"]) else changed
        candidates = {}
        targets = set(targets)
        areas = {}
        for idx, location in enumerate(locations):
            if location[0] in targets:
                areas.setdefault(location[:3], []).append(idx)
        shown = set()
        for case, indices in areas.items():
            path, first, last = case
            matches = nearest(matrix[indices], matrix, locations, limit, omit=case)
            for match in matches:
                other = (match["path"], *match["case_lines"])
                pair = tuple(sorted((case, other)))
                if match["score"] >= args.min_score and pair not in shown:
                    candidates.setdefault(path, []).append(dict(source_lines=[first, last], **match))
                    shown.add(pair)
        db.execute("insert or replace into state values('offered_criteria',?)", (json.dumps(manifest["criteria"]),))
        db.execute("insert or replace into state values('offered',?)", (fingerprint,))
        output(status="review", cache=cache_location, fingerprint=fingerprint, snapshot=snapshot, documents=len(files), changed=changed,
               removed=removed, guidance_changed=guide_changes, examined_cases=len(areas),
               criteria=manifest["criteria"], candidates=candidates)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, ImportError, sqlite3.Error, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
