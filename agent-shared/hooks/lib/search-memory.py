"""Committed memory lookup for UserPromptSubmit; no model or external index required."""

from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys
import unicodedata

import personal_memory as personal
from memory_snapshot import file_scope, pinned_command, scan, startup_content, startup_paths, visible_body


# Transcript replay found 5 observed reads among 40 second suggestions and 2 among 39 third suggestions.
MAX_AUTOMATIC_CANDIDATES = 2
MAX_DOCUMENTS = 3
MAX_BODY_CHARS = 16000
CODEX_STARTUP_BYTE_ESTIMATE = 30_000 * 4
CLAUDE_STARTUP_UNITS = 10_000


def sections(body):
    """Only explicitly self-contained H2 sections may be delivered separately."""
    frontmatter = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", body, re.DOTALL)
    if not frontmatter or not re.search(r"^retrieval: sections\s*$", frontmatter[1], re.MULTILINE):
        return "", []
    starts = []
    offset = 0
    fence = None
    for line in body.splitlines(keepends=True):
        delimiter = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if delimiter:
            mark, rest = delimiter.groups()
            if fence is None:
                fence = mark
            elif mark[0] == fence[0] and len(mark) >= len(fence) and not rest.strip():
                fence = None
        elif fence is None and line.startswith("## "):
            starts.append(offset)
        offset += len(line)
    if fence or not starts:
        return "", []
    ends = starts[1:] + [len(body)]
    return body[:starts[0]], [body[start:end] for start, end in zip(starts, ends)]


def index_block(body, digest):
    return ["<personal-memory-index>", f"索引の版: {digest[:8]}", body, "</personal-memory-index>"]


def history_arguments(projects):
    return [arg for project in projects for arg in ("--project", project)]


def history_database():
    if "AGENT_HISTORY_DB" in os.environ:
        return os.environ["AGENT_HISTORY_DB"]
    default = personal.STATE / "history.sqlite3"
    return str(default) if default.is_file() else None


def remote_identity(remote):
    ports = {"ssh": "22", "git+ssh": "22", "https": "443", "http": "80", "git": "9418"}
    if "://" in remote:
        scheme, _, rest = remote.partition("://")
        if scheme not in ports:
            return ""
        authority, _, path = rest.partition("/")
        host = authority.rsplit("@", 1)[-1].removesuffix(":" + ports[scheme])
    else:
        match = re.fullmatch(r"(?:[^/:@]+@)?([^/:]+):([^\\].*)", remote)
        if not match or re.match(r"^[A-Za-z]:[/\\]", remote):
            return ""
        host, path = match.groups()
    path = path.removeprefix("/").removesuffix("/").removesuffix(".git")
    return f"{host.lower()}/{path}" if host and path else ""


def bash_path(path):
    if os.name == "nt" and path.drive.endswith(":"):
        temp = os.environ.get("TEMP")
        if temp and path.is_relative_to(temp):
            return (Path("/tmp") / path.relative_to(temp)).as_posix()
        return "/" + path.drive[0].lower() + path.as_posix()[2:]
    return path.as_posix()


def project_source(cwd, logical_directory=None):
    directory = logical_directory or bash_path(cwd)
    env = os.environ.copy()
    if "GIT_CONFIG_KEY_0" not in env:
        env.pop("GIT_CONFIG_COUNT", None)

    def read(*args):
        try:
            return subprocess.check_output(args, cwd=cwd, env=env, stderr=subprocess.DEVNULL,
                                           encoding="utf-8").rstrip("\n")
        except (OSError, subprocess.CalledProcessError):
            return ""

    origin = read("git", "remote", "get-url", "origin")
    identity = remote_identity(origin)
    slug = identity or re.sub(r"^(?:ssh|git\+ssh|https?|git)://", "", origin.removesuffix(".git")).split("@", 1)[-1]
    if not identity:
        configured = read("git", "config", "--local", "--get", "agentMemory.projectId")
        if re.fullmatch(r"[a-zA-Z0-9._-]+", configured):
            identity = "local:" + configured
        elif re.fullmatch(r"[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", configured):
            host, path = configured.split("/", 1)
            slug = identity = f"{host.lower()}/{path}"
        else:
            identity = "directory:" + directory
    if not slug:
        root = read("ghq", "root") or read("git", "config", "--get", "ghq.root") or "~/ghq"
        root = Path(os.path.expanduser(root.partition("\n")[0]))
        slug = cwd.relative_to(root).as_posix() if cwd != root and cwd.is_relative_to(root) else directory
    return "projects/" + re.sub(r"[:/\\]", "-", slug) + ".md", identity


def project_hashes(identity):
    data = identity.encode()
    blob = f"blob {len(data)}\0".encode() + data
    return [f"repo-{hashlib.new(algorithm, blob).hexdigest()}" for algorithm in ("sha1", "sha256")]


def history_projects(project, identity):
    if not project:
        return []
    names = [Path(project).stem]
    if not identity.startswith("directory:"):
        names.extend(project_hashes(identity.lower() if identity.startswith("github.com/") else identity))
    return list(dict.fromkeys(names))


def project_path(db, paths, identity, slug_path):
    def repository(path):
        lines = personal.body(db, paths[path]).splitlines()
        if not lines or lines[0] != "---":
            return ""
        values = []
        for line in lines[1:]:
            if line == "---":
                break
            if line.startswith("repository: "):
                values.append(line.removeprefix("repository: "))
        return "\n".join(values)

    def hashed(name):
        # 他端末からの同期では、移行元のハッシュ形式が違う場合がある。
        primary, secondary = [f"projects/{key}.md" for key in project_hashes(name)]
        if sha256_first:
            primary, secondary = secondary, primary
        return secondary if secondary in paths and primary not in paths else primary

    sha256_first = db is not None and len(personal.first_revision(db)) == 64
    known = "" if identity.startswith("directory:") else hashed(identity)
    if known in paths:
        return known
    if slug_path in paths:
        owner = repository(slug_path)
        if owner == identity or (not owner and "projects/.repository-routing-v1" not in paths):
            return slug_path
    if not identity.startswith("github.com/"):
        return known
    fallback = hashed(identity.lower())
    if fallback in paths:
        return fallback
    matches = [path for path in paths
               if (path.lower() == slug_path.lower() or re.fullmatch("projects/repo-.*[.]md", path, re.I))
               and repository(path).lower() == identity.lower()]
    if len(matches) > 1:
        raise ValueError("同じ接続先のプロジェクト記憶が複数あります。登録先を確認してください。")
    return matches[0] if matches else fallback


def claude_size(text):
    return len(text.encode("utf-16-le")) // 2


def startup(mode, snapshot, bodies, project, history):
    slug = Path(project).stem if project else ""
    note = f"取得元はこの端末の SQLite の確定版 {snapshot} です。追加の本文は索引で選び、lookup で取得してください。"
    if not project:
        project_note = "プロジェクト記憶の共有には Git の接続先か agentMemory.projectId が必要です。"
    else:
        project_note = f"現在のプロジェクト slug: {slug}(プロジェクト記憶: {project if project in bodies else 'なし'})"

    index = bodies["MEMORY.md"]
    block = "\n".join(index_block(index, personal.digest(index)))
    scan("\n".join([*bodies, *bodies.values()]))
    documents, rules, omitted = startup_content(bodies, project)
    extra = {path: text for path, text in rules.items() if path not in ("CORE.md", project)}
    titles = {"CORE.md": "## 全体価値観と方針", project: f"## プロジェクト記憶 ({slug})"}
    docs = {path: titles[path] + "\n" + visible_body(body, path, source=bodies[path]).rstrip("\n")
            for path, body in documents.items()}
    complete = [path for path in docs if path not in omitted]

    header = [f"個人永続記憶。{note}"]
    if mode in ("startup", "project"):
        header.append(project_note)
        if len(history) > 1 and history_database():
            header.append(f"作業履歴の検索には {shlex.join(history_arguments(history))} を指定します。")

    def render(*parts, tag="personal-memory"):
        return "\n".join([f"<{tag}>", *header, *(p for p in parts if p), f"</{tag}>\n"])

    def recovery(*args):
        command = pinned_command(snapshot, *args)
        if os.name == "nt":
            return f"Git Bash:\n{command}\nPowerShell:\n{pinned_command(snapshot, *args, powershell=True)}"
        return command

    def fit(parts, tag, size=claude_size, limit=CLAUDE_STARTUP_UNITS):
        output = render(*parts.values(), tag=tag)
        if size(output) <= limit:
            return output
        warnings = {
            path: (f"<personal-memory-warning>{path} は出力上限を超えます。"
                   f"次のコマンドで全文を取得してください。\n{recovery(path)}\n"
                   "</personal-memory-warning>")
            for path in parts
        }
        excerpts = {path: rules[path] + "\n" + warnings[path] for path in parts if path in docs and path in rules}
        for alternatives in (excerpts, warnings):
            for path in sorted(alternatives, key=lambda p: size(parts[p]), reverse=True):
                replacement = alternatives[path]
                if size(replacement) < size(parts[path]):
                    parts[path] = replacement
                    output = render(*parts.values(), tag=tag)
                    if size(output) <= limit:
                        return output
        return render("<personal-memory-warning>個別の案内が上限を超えます。"
                      "次のコマンドで起動時の決定を取得してください。",
                      recovery("--rules", project or ""), "</personal-memory-warning>", tag=tag)

    if mode == "startup":
        output = render(*docs.values(), *extra.values(), block)
        if len(output.encode()) <= CODEX_STARTUP_BYTE_ESTIMATE:
            return output, [*complete, "MEMORY.md"]
        return fit({**docs, **extra}, "personal-memory", lambda s: len(s.encode()), CODEX_STARTUP_BYTE_ESTIMATE), []

    # Claude は各 hook の出力が UTF-16 で 10,000 単位を超えると全文をプレビューに置き換える。
    if mode == "project":
        tag = "personal-memory-project"
        output = render(docs.get(project), tag=tag)
        delivered = [project] if project in complete else []
        if claude_size(output) > CLAUDE_STARTUP_UNITS:
            output = fit({project: docs[project]}, tag)
            delivered = []
        if claude_size(output + block + "\n") <= CLAUDE_STARTUP_UNITS:
            output += block + "\n"
            delivered.append("MEMORY.md")
        return output, delivered

    core = docs.get("CORE.md", "")
    output = render(core)
    delivered = ["CORE.md"] if "CORE.md" in complete else []
    tag = "personal-memory-rules"
    supplement = fit(extra, tag)
    if claude_size(output) > CLAUDE_STARTUP_UNITS:
        # 並行する hook の片方だけが届く場合があるため、分割時は全文の既読を記録しない。
        delivered = []
        first = ("全体方針 (1/2)。同じ版の続きが届かなければ次のコマンドで全文を取得してください。\n"
                 + recovery("CORE.md"))
        size = claude_size(render(first)) + 1
        offset = cut = 0
        for line in core.splitlines(keepends=True):
            size += claude_size(line)
            if size > CLAUDE_STARTUP_UNITS:
                break
            offset += len(line)
            if not line.strip():
                cut = offset
        continuation = render("全体方針の続き (2/2)", core[cut:], *extra.values(), tag=tag)
        if cut and claude_size(continuation) <= CLAUDE_STARTUP_UNITS:
            output = render(first, core[:cut])
            supplement = continuation
        else:
            output = fit({"CORE.md": core}, "personal-memory")
    if mode == "core":
        return output, delivered

    return supplement, []


HIRAGANA = {i: i - 0x60 for i in range(0x30A1, 0x30F7)}
WORD = re.compile(r"[a-z][a-z0-9_+-]+|[一-龯々]{2,}|[ァ-ヺー]{2,}|[ぁ-ゖー]{3,}")


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold()


def fold(text):
    return text.translate(HIRAGANA).replace("_", "").replace("-", "")


def tokens(text):
    for word in WORD.findall(text):
        if word.isascii():
            yield fold(word)
            yield from re.findall(r"[a-z][a-z0-9+]+", word)
        elif "一" <= word[0] <= "龯" or word.startswith("々"):
            for i in range(len(word) - 1):
                yield word[i:i + 2]
        else:
            yield fold(word)


class Query:
    def __init__(self, prompt, manual):
        text = normalize(prompt).strip()
        self.manual = manual
        self.text = fold(text)
        self.words = set(tokens(text)) - {
            "今回", "確認", "作業", "実行", "問題", "対応", "ゆーざー", "あたし", "わたくし",
            "the", "and", "for", "is", "to", "of", "in"}
        self.phrases = {s.strip() for s in re.findall(r'[「『"“]([^」』"”\r\n]+)[」』"”]', self.text)
                        if s.strip()}
        if self.text and (manual or self.words):
            self.phrases.add(self.text)
        self.terms = {word for word in self.text.split() if len(word) >= 2} if manual else set()

    def matches(self, text):
        if not text or not (self.words or self.phrases):
            return set()
        text = normalize(text)
        folded = fold(text)
        hits = self.words.intersection(tokens(text))
        kana = (fold(word) for word in re.findall(r"[ァ-ヺー]{3,}", text))
        hits.update(word for word in kana if word in self.text)
        hits.update(phrase for phrase in self.phrases | self.terms if phrase in folded)
        return hits


def ranked_paths(bodies, project, query):
    index = {path: (title, cue)
             for title, path, cue in re.findall(r"^- \[([^\]]+)\]\(([^)]+)\)(?:[ \t]*—[ \t]*(.*))?",
                                                bodies["MEMORY.md"], re.MULTILINE)}
    ranks = {}
    for path, body in bodies.items():
        if path in ("MEMORY.md", "CONVENTIONS.md"):
            continue
        title, cue = index.get(path, ("", ""))
        headings = [heading.replace("プロジェクト記憶", "")
                    for heading in re.findall(r"^#{1,6} .+", body, re.MULTILINE)]
        titles = [title, *(h[2:] for h in headings if h.startswith("# "))]
        description = re.search(r"^description: (.+)", body, re.MULTILINE)
        title_hits = query.matches("\n".join(titles))
        subject = title_hits | query.matches("\n".join([path, cue, description[1] if description else ""]))
        metadata = subject | query.matches("\n".join(headings))
        hits = metadata | query.matches(visible_body(body, path))
        if hits:
            exact = any(fold(normalize(title).strip()) in query.phrases for title in titles)
            ranks[path] = (exact, len(subject & query.phrases), len(hits & query.phrases),
                           len(hits & query.terms),
                           sum(term.isascii() for term in subject), len(title_hits), len(subject), len(metadata),
                           path == project, len(hits), sum(map(len, hits)))
    paths = sorted(ranks, key=ranks.get, reverse=True)
    if query.manual and paths and ranks[paths[0]][0]:
        return [path for path in paths if ranks[path][0]], [path for path in paths if not ranks[path][0]]
    return paths, []


def send_context(text):
    output = {"hookEventName": "UserPromptSubmit", "additionalContext": text}
    print(json.dumps({"hookSpecificOutput": output}, ensure_ascii=False), flush=True)


def main():
    mode, *args = sys.argv[1:]
    via_bash = mode == "--bash"
    if via_bash:
        cwd, mode, *args = args
    else:
        cwd = Path.cwd()
    if mode == "--hook":
        mode, cwd = args
        if mode not in ("startup", "core", "rules", "project", "lookup", "slug", "history-projects"):
            raise ValueError("記憶フックの引数を確認してください。")
        event = json.load(sys.stdin)
    else:
        if mode in ("search", "lookup"):
            if not args or not args[0]:
                raise ValueError("検索語か文書の相対パスを指定してください。")
            if not personal.active():
                raise ValueError("個人記憶 DB がありません。memory-sqlite status で確認してください。")
        elif mode not in ("slug", "history-projects") or args:
            raise ValueError("search・lookup・slug・history-projects のいずれかを指定してください。")
        event = {"prompt": " ".join(args), "memory_lookup_manual": True}
    logical_directory = os.environ.pop("AGENT_MEMORY_BASH_CWD", None)
    slug_path, identity = project_source(Path(cwd), logical_directory)
    manual = event.get("memory_lookup_manual", False)
    prompt = event.get("prompt", "")
    identify = mode in ("slug", "history-projects")
    try:
        with (nullcontext() if identify and not personal.active() else personal.connect()) as db:
            snapshot = personal.current(db) if db is not None else None
            paths = {p: oid for p, oid in personal.tree(db, snapshot).items()
                     if not p.startswith("notebooks/")} if db is not None else {}
            project = project_path(db, paths, identity, slug_path)
            history = history_projects(project, identity)
            if identify:
                print(Path(project).stem if mode == "slug" else "\n".join(history))
                return
            if mode in ("lookup", "search"):
                names = [prompt] if prompt in paths else prompt.split()
                requested = list(dict.fromkeys(names)) if manual and all(p.endswith(".md") for p in names) else []
                exact_paths = [p for p in requested if p in paths]
                missing = [p for p in requested if p not in paths]
                targets = exact_paths if requested else [p for p in paths if p.endswith(".md")]
            else:
                targets = startup_paths(db, snapshot, project, paths)
            bodies = personal.read(db, snapshot, sorted(set(targets) | {"MEMORY.md"}))
    except (OSError, ValueError, sqlite3.Error):
        if mode != "lookup" or manual:
            raise
        send_context("<personal-memory-warning>個人記憶を取得できません。"
                     "memory-sqlite status で保存先と版を確認してください。</personal-memory-warning>")
        return

    if mode in ("lookup", "search"):
        if not manual and re.fullmatch(r"(?:[\s。！!、,．.]|承認(?:した|します)?|再開(?:せよ|して|してください)?)+", prompt):
            prompt = ""
        query = Query(prompt, manual)
        documents, related = (exact_paths, []) if requested else ranked_paths(bodies, project, query)
    if mode == "search":
        scan("\n".join([bodies["MEMORY.md"], *documents, *related]))
        print(f"個人記憶の候補 {len(documents) + len(related)}件（確定版 {snapshot}、本文は未取得）")
        for path in documents + related:
            print(path)
        return

    session = event.get("session_id", "")
    cache = core_cache = None
    seen = {}

    def load(path):
        try:
            loaded = json.loads(path.read_text())
        except (ValueError, OSError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    if session:
        # 子エージェントは親と同じ session_id で来ることがある。会話が別なので記録も分ける。
        agent = str(event.get("agent_id") or "")
        key = hashlib.sha256((str(personal.DATABASE.resolve()) + "\0" + session + "\0" +
                              (event.get("transcript_path") or "") + ("\0" + agent if agent else "")).encode()).hexdigest()
        directory = Path.home() / ".cache" / "agent-memory-lookup"
        # cache は「既読の本文を再注入しない」ための最適化。sandbox 内 (入れ子の claude -p など) で
        # ~/.cache に書けない場合は cache 無しで続け、検索・取得そのものは止めない
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            pass
        else:
            cache = directory / (key + ".json")
            # Claude's CORE startup hook runs in parallel with the project hook, so it records
            # what it delivered in its own file instead of writing the shared record. Retrievals
            # recorded in the shared file after startup take precedence over the startup record.
            core_cache = directory / (key + ".core.json")
            seen = {**load(core_cache), **load(cache)}

    def remember(path, body):
        seen[path] = personal.digest(body)

    def remember_document(path, body):
        remember(path, body)
        preamble, parts = sections(body)
        for index, part in enumerate(parts):
            remember(f"{path}#section-{index}", preamble + part)

    def save(target=None):
        target = target or cache
        if not target:
            return
        try:
            temporary = target.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(json.dumps(seen))
            temporary.replace(target)
        except OSError:
            # 書き直せなかった古い記録を次の入力が信じると、新しい会話に渡していない文書を既読と扱う。
            try:
                target.unlink()
            except OSError:
                pass

    if mode != "lookup":
        output, delivered = startup(mode, snapshot, bodies, project, history)
        sys.stdout.buffer.write(output.encode())
        sys.stdout.buffer.flush()
        seen = {}
        for path in delivered:
            remember_document(path, bodies[path])
        if mode != "rules":
            save(core_cache if mode == "core" else cache)
        return

    index_content = bodies["MEMORY.md"]
    selected = []
    known = []
    deferred = documents[MAX_DOCUMENTS:] if manual else []
    oversized = []
    size = 0
    deliveries = []
    # Choose the relevance set before subtracting already-read content.
    for path in documents[:MAX_DOCUMENTS] if manual else documents:
        body = bodies[path]
        if seen.get(path) == personal.digest(body):
            known.append(path)
            continue
        if not manual:
            deferred.append(path)
            continue
        preamble, parts = sections(body)
        def matches_prompt(content):
            return query.matches(visible_body(content, path))

        matching = [(index, part) for index, part in enumerate(parts) if matches_prompt(part)]
        # A document-level match or shared-condition query needs the whole document.
        shared_text = re.sub(r"\A---\r?\n.*?\r?\n---\r?\n", "", preamble, count=1, flags=re.DOTALL)
        shared_match = matches_prompt(shared_text)
        if not exact_paths and matching and not shared_match:
            unread = [(index, part) for index, part in matching
                      if seen.get(f"{path}#section-{index}") != personal.digest(preamble + part)]
            if not unread:
                known.append(path + "（該当節: " + ", ".join(part.splitlines()[0][3:] for _, part in matching) + "）")
                continue
            excerpt = preamble + "\n".join(part for _, part in unread)
            updates = [(f"{path}#section-{index}", preamble + part) for index, part in unread]
            label = "節取得: " + ", ".join(part.splitlines()[0][3:] for _, part in unread)
        else:
            excerpt = body
            updates = None
            label = "全文取得"
        if "<!-- decision:" in excerpt:
            label += f"（決定の既定範囲 {file_scope(path)}）"
        excerpt = visible_body(excerpt, path, source=body if updates is not None else None)
        if size + len(excerpt) <= MAX_BODY_CHARS:
            selected.append((path, body, excerpt, label))
            deliveries.append((path, body, updates))
            size += len(excerpt)
        else:
            deferred.append(path)
            if len(visible_body(body, path)) > MAX_BODY_CHARS:
                oversized.append((path, body))

    # Scan whole documents before giving out an excerpt or a pinned read command.
    scan("\n".join([index_content, *documents, *related, *missing, *(body for _, body, _, _ in selected),
                    *(body for _, body in oversized)]))

    lines = [f"[記憶検索] 確定済み記憶の語句検索: {len(documents) + len(related)}件一致、本文取得{len(selected)}件。"]
    hook = Path(__file__).resolve().parent.parent / "inject-memory.sh"
    command = f"bash {shlex.quote(str(hook))}"
    if os.name == "nt" and not via_bash:
        executable = Path(sys.executable).as_posix().replace("'", "''")
        powershell = f"& '{executable}' -B " + '"$HOME/.agent-shared/hooks/lib/search-memory.py"'
        if manual:
            command = powershell
    lookup_command = f"{command} lookup"
    index_digest = personal.digest(index_content)
    index_version = index_digest[:8]
    index_delivered = False
    if manual:
        lines.append(f"取得元の確定版: {snapshot}")
        if missing:
            lines.append("この版にない文書: " + ", ".join(missing))
    elif seen.get("MEMORY.md") == index_digest:
        # この hook からは、渡した索引が会話に残っているかを確かめられない (巻き戻しや、記録を作り直さない圧縮がある)。
        # 版を示して、読む側が会話にある索引と照合できるようにする。
        lines.append(f"会話の索引 (版 {index_version}) を参照。版が違うか見当たらなければ再取得。")
    else:
        lines.extend(index_block(index_content, index_digest))
        index_delivered = True
    if related:
        lines.append("その他の候補（未取得）: " + ", ".join(related))
    if known:
        lines.append("既読の同一版: " + ", ".join(known))
    if deferred:
        if manual:
            lines.append(f"取得上限（{MAX_DOCUMENTS}件・本文計{MAX_BODY_CHARS}文字）による未取得: " + ", ".join(deferred))
            if len(oversized) < len(deferred):
                lines.append(f"未取得の文書は {lookup_command} '<対象の相対パス>' で個別に取得してください。")
            if oversized:
                lines.append("1 件で本文上限を超える文書は、検査済みの確定版から次のコマンドで取得してください。")
                for path, _ in oversized:
                    if path == "MEMORY.md":
                        lines.append(f"索引の版: {index_version}")
                    lines.append(pinned_command(snapshot, path, powershell=os.name == "nt" and not via_bash))
        else:
            lines.append("語句検索の候補: " + ", ".join(deferred[:MAX_AUTOMATIC_CANDIDATES]))
    if not manual:
        if os.name == "nt":
            lines.append(f"以下は Git Bash 用です。PowerShell では {powershell} に同じ引数を渡してください。")
        lines.append(f"文脈に合わせて検索し直すには {command} search '<検索語>'。")
        lines.append(f"取得は {lookup_command} '<相対パスか検索語>'。索引は MEMORY.md。パスは1回{MAX_DOCUMENTS}件まで。")
        if known:
            lines.append("既読は注入記録。本文は会話で確認。")
    for path, _, excerpt, label in selected:
        # 手で取り直した索引にも版を付け、次の入力の案内と照合できるようにする。
        version = [f"索引の版: {index_version}"] if path == "MEMORY.md" else []
        lines.extend([f"\n<retrieved-memory path={json.dumps(path)}>", label, *version, excerpt, "</retrieved-memory>"])
    send_context("\n".join(lines))
    for path, body, updates in deliveries:
        if updates is None:
            remember_document(path, body)
        else:
            for key, content in updates:
                remember(key, content)
    if index_delivered:
        seen["MEMORY.md"] = index_digest
    save()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        main()
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(f"記憶の検索・取得を完了できません: {error}", file=sys.stderr)
        detail = getattr(error, "stderr", None)
        if detail:
            print(detail.decode("utf-8", "replace").rstrip(), file=sys.stderr)
        sys.exit(2)
