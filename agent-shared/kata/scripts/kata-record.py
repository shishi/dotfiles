#!/usr/bin/env python3
"""kata の実行イベントを JSONL へ追記する。

プロンプト全文・コード・差分などの本文は保存しない (許可リストの鍵だけを残す)。
計測の失敗で通常作業を止めないよう、呼び出し側は失敗を無視できる。
LLM は起動しない。
"""

import argparse
import json
import os
import sys
import time

ALLOWED = {
    "task_id", "run_id", "parent_run_id", "session_id", "parent_session_id",
    "harness", "model", "reasoning", "kata_version", "upstream_commit",
    "context_mode", "config", "playbook", "skills", "steps", "child_run_ids",
    "started_at", "finished_at", "status", "retries", "usage", "review_gate",
    "tests", "duration_seconds",
}
USAGE_KEYS = {
    "input_tokens", "output_tokens", "cached_input_tokens",
    "cache_read_input_tokens", "cache_creation_input_tokens",
    "reasoning_tokens", "total_tokens", "source", "kind",
}


NESTED_KEYS = {
    "review_gate": {"attempt", "spec", "correctness"},
    "tests": {"status", "passed", "failed"},
}
ID_KEYS = {
    "task_id", "run_id", "parent_run_id", "session_id", "parent_session_id",
    "harness", "model", "reasoning", "kata_version", "upstream_commit",
    "context_mode", "config", "playbook", "status",
}
LIST_KEYS = {"skills", "steps", "child_run_ids"}


def scrub(event):
    """許可リストの鍵だけを残し、入れ子の本文を保存しない。

    識別子は短い文字列だけを認め、リストは短いスカラーだけを残す。
    usage / review_gate / tests 以外の入れ子 dict は捨てる。
    """
    out = {}
    for key, value in event.items():
        if key not in ALLOWED:
            continue
        if key in NESTED_KEYS:
            if isinstance(value, dict):
                out[key] = {k: v for k, v in value.items()
                            if k in NESTED_KEYS[key] and isinstance(v, (str, int, float, bool)) and not (isinstance(v, str) and len(v) > 64)}
            continue
        if key == "usage":
            out[key] = value
            continue
        if isinstance(value, dict):
            continue
        if key in LIST_KEYS and isinstance(value, list):
            out[key] = [x for x in value if isinstance(x, (str, int, float, bool)) and not (isinstance(x, str) and len(x) > 64)]
            continue
        if isinstance(value, list):
            continue
        if key in ID_KEYS and isinstance(value, str) and len(value) > 128:
            continue
        if key == "config" and isinstance(value, str) and len(value) > 64:
            continue
        if isinstance(value, str) and len(value) > 256:
            continue
        out[key] = value
    return out


def resolve_config():
    here = os.path.dirname(os.path.abspath(__file__))
    for rel in (os.path.join("..", "policies", "models.json"), os.path.join("..", "profiles.json")):
        try:
            with open(os.path.normpath(os.path.join(here, rel)), encoding="utf-8") as fh:
                cfg = json.load(fh)
            measurement = cfg.get("measurement")
            if isinstance(measurement, dict):
                return measurement
        except (OSError, ValueError):
            continue
    return {}


def fill_versions(event):
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.normpath(os.path.join(here, "..", "policies", "upstream.json")),
        os.path.normpath(os.path.join(here, "..", "upstream.json")),
    ]
    for path in candidates:
        try:
            with open(os.path.normpath(path), encoding="utf-8") as fh:
                meta = json.load(fh)
            event.setdefault("kata_version", meta.get("kataVersion"))
            event.setdefault("upstream_commit", meta.get("commit"))
            break
        except (OSError, ValueError):
            continue
    event.setdefault("kata_version", os.environ.get("KATA_VERSION"))
    event.setdefault("upstream_commit", os.environ.get("KATA_UPSTREAM_COMMIT"))


def main():
    parser = argparse.ArgumentParser(description="Append one kata measurement event as JSONL.")
    measurement = resolve_config()
    parser.add_argument("--file", default=None)
    parser.add_argument("--json", help="event JSON (default: read stdin)")
    args = parser.parse_args()

    if measurement.get("enabled") is False:
        return 0
    args.file = os.path.expanduser(
        args.file or os.environ.get("KATA_EVENTS") or measurement.get("eventsFile")
        or "~/.local/state/kata/events.jsonl")

    try:
        raw = args.json if args.json is not None else sys.stdin.read()
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("event must be a JSON object")
    except ValueError as exc:
        print(f"kata-record: invalid event JSON: {exc}", file=sys.stderr)
        return 2

    event = scrub(event)
    if isinstance(event.get("usage"), dict):
        cleaned = {}
        for k, v in event["usage"].items():
            if k not in USAGE_KEYS:
                continue
            if k in ("source", "kind"):
                if isinstance(v, str) and v in ("measured", "estimated", "unavailable", "cumulative", "incremental"):
                    cleaned[k] = v
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cleaned[k] = v
        event["usage"] = cleaned
    else:
        event.pop("usage", None)
    fill_versions(event)
    if event.get("kata_version") is None:
        event.pop("kata_version", None)
    if event.get("upstream_commit") is None:
        event.pop("upstream_commit", None)
    event.setdefault("recorded_at", int(time.time()))
    started, finished = event.get("started_at"), event.get("finished_at")
    if isinstance(started, (int, float)) and isinstance(finished, (int, float)) and "duration_seconds" not in event:
        event["duration_seconds"] = finished - started

    directory = os.path.dirname(os.path.abspath(args.file))
    if not os.path.isdir(directory):
        os.makedirs(directory, mode=0o700, exist_ok=True)
        try:
            os.chmod(directory, 0o700)
        except OSError:
            pass
    line = json.dumps(event, ensure_ascii=False, sort_keys=True)
    fd = os.open(args.file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
