from contextlib import closing
from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
import sqlite3
from urllib.parse import urlsplit
from urllib.request import url2pathname

from memory_sources import entry, json_body, public_fields, utc_timestamp


def record(project, kind, source, timestamp, body):
    return entry(project, kind, source, timestamp, body, (source, kind, timestamp, body))


def start_time(path):
    with path.open(encoding="utf-8") as stream:
        first = stream.readline()
    return datetime.fromisoformat(json.loads(first)["created_at"]).timestamp() if first else 0


def antigravity(path, source, project, since):
    if start_time(path) <= since:
        return
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            step = json.loads(line)
            origin = f"{source}:{step['step_index']}"
            timestamp = utc_timestamp(step.get("created_at"))
            kind = {"USER_INPUT": "user", "PLANNER_RESPONSE": "assistant",
                    "GENERIC": "tool", "ERROR_MESSAGE": "tool"}.get(step["type"])
            if not kind:
                continue
            if isinstance(step.get("content"), str):
                row = record(project, kind, origin, timestamp, step["content"])
                if step["type"] == "ERROR_MESSAGE":
                    row["failure"] = "error"
                yield row
            for i, call in enumerate(step.get("tool_calls", [])):
                yield record(project, "tool", f"{origin}:call:{i}", timestamp, json_body(public_fields(call)))
            if step.get("error"):
                yield dict(record(project, "tool", origin + ":error", timestamp, json_body(public_fields(step["error"]))),
                           failure="error")


def readonly(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


ELIGIBLE = """
WITH RECURSIVE eligible(id,directory) AS (
    SELECT id,directory FROM session_v2 WHERE time_created > ?1
        AND parent_id IS NULL AND fork_session_id IS NULL
    UNION
    SELECT s.id,s.directory FROM session_v2 s JOIN eligible e
        ON e.id=coalesce(s.parent_id,s.fork_session_id) WHERE s.time_created > ?1
)
"""


def opencode(path, source, project_for, since):
    with readonly(path) as db:
        db.execute("BEGIN")
        projects = {}
        for cwd, session, message, ordinal, kind, created, data in db.execute(ELIGIBLE + """
            SELECT s.directory, s.id, m.id, -1, m.type, m.time_created, m.data
              FROM session_message m JOIN eligible s ON s.id=m.session_id WHERE m.type='user'
            UNION ALL
            SELECT s.directory, s.id, p.message_id, p.ordinal, p.type, p.time_created, p.data
              FROM session_part p JOIN eligible s ON s.id=p.session_id WHERE p.type IN ('text','tool')
        """, (since * 1000,)):
            if cwd not in projects:
                projects[cwd] = project_for(Path(cwd))
            origin = f"{source}:{session}:{message}:{ordinal}"
            timestamp = datetime.fromtimestamp(created / 1000, timezone.utc).isoformat(timespec="microseconds")
            part = json.loads(data)
            if kind == "tool":
                state = part["state"]
                tool = {k: state[k] for k in ("status", "input", "content", "error") if k in state}
                body = json_body(public_fields(dict(tool, name=part["name"])))
            else:
                body = part["text"]
            yield record(projects[cwd], "assistant" if kind == "text" else kind, origin, timestamp, body)


def eligible(session, parents, paths, since):
    parent = parents.get(session)
    seen = {session}
    while parent:
        if parent in seen:
            raise ValueError("会話の親子関係が循環しています。")
        if parent not in paths:
            raise FileNotFoundError
        if start_time(paths[parent]) <= since:
            return
        seen.add(parent)
        parent = parents.get(parent)
    return True


def conversation(path, source, *, parents, paths, workspaces, since, project_for):
    session = path.parents[2].name
    if not eligible(session, parents, paths, since):
        return
    cwd = workspaces.get(session, path.parents[2])
    yield from antigravity(path, source, project_for(cwd), since)


def antigravity_index(home, running=None):
    root = home / ".gemini/antigravity-cli"
    summaries = root / "conversation_summaries.db"
    workspaces = {}
    parents = {}
    if summaries.is_file():
        with readonly(summaries) as db:
            fields = {row[1] for row in db.execute("PRAGMA table_info(conversation_summaries)")}
            if running is not None and {"status", "not_fully_idle", "killed"} <= fields:
                running.update(row[0] for row in db.execute("""
                    SELECT conversation_id FROM conversation_summaries
                    WHERE NOT killed AND (not_fully_idle OR status='CASCADE_RUN_STATUS_RUNNING')
                """))
            for session, uris, parent in db.execute(
                "SELECT conversation_id, workspace_uris, parent_conversation_id FROM conversation_summaries"
            ):
                parents[session] = parent
                locations = json.loads(uris or "[]")
                if len(locations) == 1:
                    url = urlsplit(locations[0])
                    if url.scheme == "file" and not url.netloc:
                        workspaces[session] = Path(url2pathname(url.path))
    paths = {p.parents[2].name: p for p in (root / "brain").glob("*/.system_generated/logs/transcript_full.jsonl")
             if not any(part.is_symlink() for part in (p, *p.parents[:3]))}
    return parents, paths, workspaces


def opencode_database():
    return Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "opencode/opencode.db"


def sessions(since, *, resumed=None, pending=None):
    home = Path.home()
    opendb = opencode_database()
    if opendb.is_file():
        with readonly(opendb) as db:
            if pending is not None:
                fields = {row[1] for row in db.execute("PRAGMA table_info(session_v2)")}
                if {"time_busy", "time_idle"} <= fields:
                    running = """SELECT s.id,s.directory FROM session_v2 s
                                 WHERE s.time_busy > coalesce(s.time_idle, 0)"""
                else:
                    running = """SELECT s.id,s.directory
                                 FROM session_v2 s JOIN session_part p ON s.id=p.session_id
                                 WHERE p.type='tool' AND json_extract(p.data,'$.state.status') IN ('pending','running')
                                 GROUP BY s.id,s.directory"""
                for session, cwd in db.execute(ELIGIBLE + ", running AS (" + running + """
                    ) SELECT * FROM running r WHERE NOT EXISTS (SELECT 1 FROM eligible WHERE id=r.id)
                """, (since * 1000,)):
                    if cwd:
                        pending(Path(cwd))
            if resumed is not None:
                for cwd, updated in db.execute(ELIGIBLE + """
                    SELECT s.directory, max(activity.time_created)
                    FROM session_v2 s JOIN (
                        SELECT session_id,time_created FROM session_message WHERE time_created > ?1
                        UNION ALL
                        SELECT session_id,time_created FROM session_part WHERE time_created > ?1
                    ) activity ON s.id = activity.session_id
                    WHERE NOT EXISTS (SELECT 1 FROM eligible WHERE id = s.id)
                    GROUP BY s.directory
                """, (since * 1000,)):
                    if cwd:
                        resumed(Path(cwd), updated / 1000)
            for session, cwd, created, parent in db.execute(ELIGIBLE + """
                SELECT s.id,s.directory,s.time_created,coalesce(s.parent_id,s.fork_session_id)
                FROM session_v2 s JOIN eligible e ON s.id=e.id
            """, (since * 1000,)):
                yield session, Path(cwd), created / 1000, parent
    running = set()
    parents, paths, workspaces = antigravity_index(home, running)
    for session, path in paths.items():
        try:
            if session not in running and path.stat().st_mtime <= since:
                continue
            created = start_time(path)
            if created > since and eligible(session, parents, paths, since):
                yield session, workspaces.get(session), created, parents.get(session) or None
            elif session in workspaces:
                if resumed is not None:
                    resumed(workspaces[session], path.stat().st_mtime)
                if session in running and pending is not None:
                    pending(workspaces[session])
        except (KeyError, OSError, ValueError, TypeError):
            continue


def sources(since, project_for):
    home = Path.home()
    opendb = opencode_database()
    if opendb.is_file():
        yield "opencode", opendb, partial(opencode, project_for=project_for, since=since)
    parents, paths, workspaces = antigravity_index(home)
    reader = partial(conversation, parents=parents, paths=paths, workspaces=workspaces, since=since,
                     project_for=project_for)
    for session, path in paths.items():
        if path.stat().st_mtime > since:
            yield f"antigravity/{session}", path, reader
