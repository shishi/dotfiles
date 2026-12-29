from collections.abc import Iterator
from compression import zstd
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path


CODEX_STATE = frozenset({
    "compacted", "inter_agent_communication_metadata", "token_usage_record",
    "turn_context", "world_state",
})
CODEX_EVENTS = frozenset({
    "agent_message", "agent_message_delta", "agent_reasoning", "agent_reasoning_delta",
    "agent_reasoning_raw_content", "agent_reasoning_raw_content_delta", "item_completed",
    "item_started", "raw_response_completed", "task_complete", "task_started",
    "thread_settings_applied", "token_count", "user_message",
})
CODEX_INTERNAL_ITEMS = frozenset({"additional_tools", "agent_message", "compaction", "compaction_summary"})
CLAUDE_STATE = frozenset({
    "ai-title", "api-request", "api-request-blob", "api-request-route", "api-request-shape",
    "atis-latch", "attachment", "call-started", "cost-state", "custom-title", "file-history-delta",
    "file-history-snapshot", "last-prompt", "mode", "permission-mode", "pr-link", "progress",
    "queue-operation", "session-owner", "summary", "system", "tools-used",
})
PRIVATE_FIELDS = frozenset({
    "analysis", "encrypted_content", "internal_chat_message_metadata_passthrough", "reasoning",
    "reasoning_content", "redacted_thinking", "thinking",
})
PRIVATE_TYPES = PRIVATE_FIELDS | {"agent_reasoning", "agent_reasoning_raw_content", "reasoning_text",
                                "reasoning_summary", "summary_text"}
TEXT_TYPES = ("text", "input_text", "output_text")
LEGACY_CONTEXT_TAGS = ("environment_context", "local-command-caveat", "local-command-stdout", "skill",
                       "system-reminder")
TOOL_DATA_FIELDS = frozenset({"action", "arguments", "content", "input", "output"})


def object_of(value):
    return value if isinstance(value, dict) else {}


def string_of(value):
    return value if isinstance(value, str) else ""


def private_item(value):
    item = object_of(value)
    return (string_of(item.get("type")) in PRIVATE_TYPES or
            item.get("channel") in ("analysis", "reasoning") or
            item.get("phase") in ("analysis", "reasoning"))


def public_fields(value):
    if isinstance(value, dict):
        return {key: public_fields(item) for key, item in value.items()
                if key not in PRIVATE_FIELDS and not private_item(item)}
    if isinstance(value, list):
        return [public_fields(item) for item in value if not private_item(item)]
    return value


def json_body(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def tool_body(value):
    return json_body({key: item if key in TOOL_DATA_FIELDS else public_fields(item)
                      for key, item in value.items() if key not in PRIVATE_FIELDS and not private_item(item)})


def items(content):
    if isinstance(content, list):
        return content
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [content]


def codex_user_role(metadata, position):
    kinds = metadata.get("content_item_kinds")
    origins = metadata.get("content_item_metadata")
    kind = string_of(kinds[position]) if isinstance(kinds, list) and position < len(kinds) else ""
    origin = object_of(origins[position]) if isinstance(origins, list) and position < len(origins) else {}
    provenance = object_of(origin.get("provenance")).get("type")
    if kind == "user.goal" and provenance in ("harness", "user"):
        return "user"
    if kind.startswith("user.") and provenance == "user":
        return "user"
    if kind and not kind.startswith("user.") and provenance in ("agents_md", "harness", "skills"):
        return None
    return "unknown"


def legacy_context(text):
    text = text.strip()
    if text.startswith("# AGENTS.md instructions for ") and "\n<INSTRUCTIONS>" in text:
        return True
    return any(text.startswith((f"<{tag}>", f"<{tag} ")) and text.endswith(f"</{tag}>")
               for tag in LEGACY_CONTEXT_TAGS)


def message_items(content, role, metadata=None, *, user_role="user"):
    for position, value in enumerate(items(content)):
        if private_item(value):
            continue
        item = object_of(value)
        item_type = item.get("type")
        kind = role
        if role == "user":
            kind = codex_user_role(metadata, position) if metadata is not None else user_role
        if kind is None:
            continue
        if item_type in ("tool_use", "tool_result", "server_tool_use", "mcp_tool_use", "mcp_tool_result"):
            yield position + 1, "tool", tool_body(item)
        elif item_type in TEXT_TYPES and isinstance(item.get("text"), str):
            if kind == "user" and metadata is None and legacy_context(item["text"]):
                kind = "unknown"
            yield position + 1, kind, item["text"]
        else:
            yield position + 1, "unknown", json_body(public_fields(value))


class CodexTranscript:
    def __init__(self):
        self.user_role = "user"

    def __call__(self, record):
        record_type = string_of(record.get("type"))
        payload = object_of(record.get("payload"))
        item_type = string_of(payload.get("type"))
        if record_type == "session_meta":
            subagent = payload.get("thread_source") == "subagent" or "subagent" in object_of(payload.get("source"))
            self.user_role = "unknown" if subagent else "user"
            return
        if record_type in CODEX_STATE or private_item(payload):
            return
        if record_type == "event_msg" and item_type in CODEX_EVENTS:
            return
        if record_type == "response_item":
            if item_type in CODEX_INTERNAL_ITEMS:
                return
            if item_type == "message":
                role = payload.get("role")
                if role in ("developer", "system"):
                    return
                if role in ("user", "assistant"):
                    metadata = object_of(payload.get("internal_chat_message_metadata_passthrough"))
                    has_provenance = "content_item_kinds" in metadata or "content_item_metadata" in metadata
                    yield from message_items(payload.get("content"), role, metadata if has_provenance else None,
                                             user_role=self.user_role)
                    return
            if item_type.endswith(("_call", "_call_output")):
                yield 1, "tool", tool_body(payload)
                return
        yield 1, "unknown", json_body(public_fields(record))


def claude_items(record):
    role = string_of(record.get("type"))
    if role in CLAUDE_STATE or any(record.get(flag) for flag in (
            "isMeta", "isCompactSummary", "isSynthetic", "isVisibleInTranscriptOnly")):
        return
    if role in ("user", "assistant"):
        origin = object_of(record.get("origin")).get("kind")
        if role == "user" and (record.get("promptSource") == "system" or origin == "system"):
            return
        message = object_of(record.get("message"))
        if private_item(message):
            return
        if (origin not in (None, "human", "sdk") or message.get("role", role) != role
                or (role == "user" and record.get("isSidechain") and origin != "human")):
            role = "unknown"
        if "content" in message:
            yield from message_items(message["content"], role)
            return
    yield 1, "unknown", json_body(public_fields(record))


def utc_timestamp(value):
    if not isinstance(value, str):
        return ""
    try:
        instant = datetime.fromisoformat(value)
        if instant.tzinfo is not None:
            return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        pass
    return ""


def entry(project, kind, source, time, body, identity):
    identifier = sha256(json.dumps((project, *identity), ensure_ascii=True).encode("ascii")).hexdigest()
    return {"id": identifier, "project": project, "kind": kind, "source": source,
            "time": time, "body": body, "key": "", "parents": []}


def open_transcript(path):
    return zstd.open(path, "rb") if path.suffix == ".zst" else path.open("rb")


def automatic_items(record, parse, format):
    if format == "codex":
        if record.get("type") not in ("response_item", "session_meta"):
            return
        payload = object_of(record.get("payload"))
        item = string_of(payload.get("type"))
        if record.get("type") == "response_item" and item != "message" and not item.endswith(("_call", "_call_output")):
            return
    elif record.get("type") not in ("user", "assistant"):
        attachment = object_of(record.get("attachment"))
        if (attachment.get("type") == "queued_command" and
                object_of(attachment.get("origin")).get("kind") == "human"):
            yield from message_items(attachment.get("prompt"), "user")
        return
    yield from parse(record)


@dataclass
class TranscriptCursor:
    offset: int = 0
    lines: int = 0
    user_role: str = "user"
    digest: bytes = b""
    resumed: bool = False

    def read_lines(self, stream, parse):
        digest = sha256()
        remaining = self.offset
        while remaining and (chunk := stream.read(min(remaining, 1024 * 1024))):
            digest.update(chunk)
            remaining -= len(chunk)
        if self.offset and not remaining and digest.digest() == self.digest:
            self.resumed = True
            if isinstance(parse, CodexTranscript):
                parse.user_role = self.user_role
        else:
            stream.seek(0)
            digest = sha256()
            self.lines = self.offset = 0
        for raw in stream:
            digest.update(raw)
            self.offset += len(raw)
            self.lines += 1
            yield self.lines, raw
            if not raw.endswith(b"\n"):
                self.offset = 0
        self.digest = digest.digest()
        if isinstance(parse, CodexTranscript):
            self.user_role = parse.user_role


def transcript(path, project, source, format, parse, *, automatic=False, cursor=None):
    with open_transcript(path) as stream:
        lines = cursor.read_lines(stream, parse) if cursor else enumerate(stream, 1)
        for line_number, raw_line in lines:
            if not raw_line.strip():
                continue
            try:
                text = raw_line.decode("utf-8-sig" if line_number == 1 else "utf-8")
                record = json.loads(text)
            except (ValueError, RecursionError):
                if not raw_line.endswith(b"\n"):
                    raise ValueError(f"JSONL の末尾の {line_number} 行目が完全な JSON ではありません。") from None
                raise ValueError(f"JSONL の {line_number} 行目を読み込めません。") from None
            if private_item(record):
                continue
            time = utc_timestamp(object_of(record).get("timestamp"))
            if automatic:
                records = automatic_items(object_of(record), parse, format)
            else:
                records = parse(record) if isinstance(record, dict) else [(1, "unknown", json_body(public_fields(record)))]
            for position, kind, body in records:
                raw_body = body.encode("utf-8")
                location = f"{source}:{line_number}:{position}"
                identity = (format, source, line_number, position)
                if format == "kata":
                    identity += (sha256(raw_body).hexdigest(),)
                yield entry(project, kind, location, time, body, identity)


def read(path: Path, project: str, source: str, format: str, *, automatic=False, cursor=None) -> Iterator[dict]:
    parsers = {"claude": claude_items, "codex": CodexTranscript()}
    try:
        if format == "note":
            data = path.read_bytes()
            digest = sha256(data).hexdigest()
            yield entry(project, "note", source, "", data.decode("utf-8"), ("note", source, digest))
        elif format in parsers:
            yield from transcript(path, project, source, format, parsers[format], automatic=automatic, cursor=cursor)
        else:
            raise ValueError("取り込み形式を codex、claude、note から指定してください。")
    except (OSError, EOFError, UnicodeError, RecursionError, zstd.ZstdError):
        raise ValueError("取り込み元を UTF-8 のデータとして読み込めません。") from None
