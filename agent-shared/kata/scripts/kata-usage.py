#!/usr/bin/env python3
"""kata の実行イベントと既存の agent-runs 記録を集計する。

- cumulative なトークン使用量は (session_id, run_id) ごとに最後の値だけを数える。
- incremental な使用量はイベントごとに合計する (試行ごとの使用量)。
- 親と子は別 run_id で数え、同じ run_id の複製は二重に数えない。
- トークンの出所 (measured / estimated / unavailable) を区別し、取得不能を 0 として扱わない。
- LLM は起動しない。入力が無い項目は null と notes で示す。
"""

import argparse
import json
import os
import sys
from collections import defaultdict


def norm_usage(raw):
    if not isinstance(raw, dict):
        return {"source": "unavailable", "kind": "incremental"}
    out = {}
    for key in ("input_tokens", "output_tokens", "cached_input_tokens",
                "cache_read_input_tokens", "cache_creation_input_tokens",
                "reasoning_tokens", "total_tokens"):
        if isinstance(raw.get(key), (int, float)):
            out[key] = raw[key]
    out["source"] = raw.get("source") if raw.get("source") in ("measured", "estimated", "unavailable") else (
        "measured" if out else "unavailable")
    out["kind"] = raw.get("kind") if raw.get("kind") in ("cumulative", "incremental") else "incremental"
    return out


def load_events(path):
    events = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    events.append(obj)
    except OSError:
        pass
    return events


def load_agent_runs(directory):
    events = []
    if not directory or not os.path.isdir(directory):
        return events
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                rec = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        usage = norm_usage(rec.get("usage") or {})
        usage["kind"] = "incremental"
        events.append({
            "task_id": None,
            "run_id": f"agent-run:{name}",
            "session_id": None,
            "harness": rec.get("provider"),
            "model": rec.get("requested_model"),
            "reasoning": rec.get("effort"),
            "status": rec.get("task_status"),
            "started_at": rec.get("started_at"),
            "finished_at": rec.get("finished_at"),
            "duration_seconds": rec.get("duration_seconds"),
            "steps": [rec.get("role")] if rec.get("role") else [],
            "usage": usage,
        })
    return events


def dedup(events):
    """完全な重複は 1 件にし、cumulative は最後の 1 件にする。run の同一性は (session_id, run_id)。"""
    seen = set()
    unique = []
    for ev in events:
        fingerprint = json.dumps(
            {k: ev.get(k) for k in ("task_id", "run_id", "session_id", "status", "started_at", "finished_at", "usage", "review_gate", "context_mode", "harness", "model", "playbook", "skills")},
            sort_keys=True, ensure_ascii=False, default=str)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        unique.append(ev)
    cumulative = {}
    kept = []
    for idx, ev in enumerate(unique):
        usage = ev.get("usage") or {}
        key = (ev.get("session_id"), ev.get("run_id"))
        if usage.get("kind") == "cumulative" and ev.get("run_id"):
            cumulative[key] = (idx, ev)
        else:
            kept.append(ev)
    kept.extend(ev for _, ev in cumulative.values())
    return kept


def token_totals(events):
    totals = {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0,
              "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0,
              "reasoning_tokens": 0, "total_tokens": 0}
    present = set()
    sources = set()
    unavailable = 0
    for ev in events:
        usage = ev.get("usage") or {}
        sources.add(usage.get("source", "unavailable"))
        if usage.get("source") == "unavailable" and not any(k in usage for k in totals):
            unavailable += 1
            continue
        for key in totals:
            if isinstance(usage.get(key), (int, float)):
                totals[key] += usage[key]
                present.add(key)
        if "total_tokens" not in usage and "input_tokens" in usage:
            totals["total_tokens"] += usage.get("input_tokens", 0) + usage.get("output_tokens", 0)
            present.add("total_tokens")
    result = {}
    for key in totals:
        result[key] = totals[key] if key in present else None
    return result, sources, unavailable


def review_stats(events):
    attempts = []
    for ev in events:
        rg = ev.get("review_gate")
        if isinstance(rg, dict) and isinstance(rg.get("attempt"), (int, float)):
            attempts.append((ev, rg))
    if not attempts:
        return {"attempts": 0, "first_pass_rate": None, "spec_fail_rate": None,
                "correctness_fail_rate": None, "first_pass_tasks": 0, "first_pass_passed": 0}
    # 初回通過率はタスクごと: 各タスクの最初の attempt==1 が両レーン pass かを数える。
    first_by_task = {}
    order = []
    for ev, rg in attempts:
        key = ev.get("task_id") or ev.get("run_id") or ev.get("session_id")
        if key is None:
            key = ("event", len(order))
        if rg.get("attempt") == 1 and key not in first_by_task:
            first_by_task[key] = (rg.get("spec") == "pass" and rg.get("correctness") == "pass")
            order.append(key)
    passed = sum(1 for ok in first_by_task.values() if ok)
    spec_fails = sum(1 for _, rg in attempts if rg.get("spec") == "fail")
    correct_fails = sum(1 for _, rg in attempts if rg.get("correctness") == "fail")
    return {
        "attempts": len(attempts),
        "first_pass_rate": (passed / len(first_by_task)) if first_by_task else None,
        "first_pass_tasks": len(first_by_task),
        "first_pass_passed": passed,
        "spec_fail_rate": spec_fails / len(attempts),
        "correctness_fail_rate": correct_fails / len(attempts),
    }


def bucket(events, keyfn, attributed=False):
    groups = defaultdict(list)
    for ev in events:
        for key in keyfn(ev):
            if key is not None:
                groups[key].append(ev)
    out = {}
    for key, evs in groups.items():
        totals, sources, _ = token_totals(evs)
        # Skill / Playbook / 工程への帰属は実行単位の使用量の割り当てであり、実測値ではない。
        source = "estimated" if attributed else (sorted(sources)[0] if len(sources) == 1 else "mixed")
        out[key] = {
            "runs": len({e.get("run_id") for e in evs if e.get("run_id")}),
            "input_tokens": totals["input_tokens"],
            "output_tokens": totals["output_tokens"],
            "reasoning_tokens": totals["reasoning_tokens"],
            "total_tokens": totals["total_tokens"],
            "token_source": source,
        }
    return out


def aggregate(events):
    for ev in events:
        ev["usage"] = norm_usage(ev.get("usage"))
    events = dedup(events)

    tasks = {}
    by_task = defaultdict(list)
    for ev in events:
        if ev.get("task_id"):
            by_task[ev["task_id"]].append(ev)
    for task_id, evs in by_task.items():
        totals, sources, unavailable = token_totals(evs)
        tasks[task_id] = {
            "runs": len({e.get("run_id") for e in evs if e.get("run_id")}),
            "tokens": {
                "input": totals["input_tokens"],
                "output": totals["output_tokens"],
                "cached_input": totals["cached_input_tokens"],
                "cache_read": totals["cache_read_input_tokens"],
                "cache_creation": totals["cache_creation_input_tokens"],
                "reasoning": totals["reasoning_tokens"],
                "total": totals["total_tokens"],
                "source": "unavailable" if unavailable and len(evs) == unavailable else (
                    sorted(sources)[0] if len(sources) == 1 else "mixed"),
                "unavailable_runs": unavailable,
            },
            "review_gate": review_stats(evs),
            "retries": sum(max(
                (e.get("retries") for e in evs if e.get("run_id") == run_id and isinstance(e.get("retries"), (int, float))),
                default=0) for run_id in {e.get("run_id") for e in evs if e.get("run_id")}),
            "statuses": sorted({e.get("status") for e in evs if e.get("status")}),
        }
        if totals["input_tokens"] is None and unavailable:
            tasks[task_id]["tokens"]["input"] = None

    return {
        "events": len(events),
        "tasks": tasks,
        "by_harness": bucket(events, lambda e: [e.get("harness")]),
        "by_model": bucket(events, lambda e: [e.get("model")]),
        "by_context_mode": bucket(events, lambda e: [e.get("context_mode")]),
        "by_skill": bucket(events, lambda e: e.get("skills") or [], attributed=True),
        "by_playbook": bucket(events, lambda e: [e.get("playbook")], attributed=True),
        "by_step": bucket(events, lambda e: e.get("steps") or [], attributed=True),
        "by_kata_version": bucket(events, lambda e: [e.get("kata_version")]),
    }


def main():
    parser = argparse.ArgumentParser(description="Aggregate kata measurement events.")
    parser.add_argument("--events", action="append", default=[],
                        help="events JSONL (repeatable, comma-separated allowed)")
    parser.add_argument("--agent-runs", default=os.path.expanduser(
        os.environ.get("KATA_AGENT_RUNS", "~/.local/state/agent-runs")))
    parser.add_argument("--compare", help="comma-separated context modes or configs to compare")
    parser.add_argument("--format", choices=["json", "text"], default="json")
    args = parser.parse_args()

    paths = []
    for item in args.events:
        paths.extend(p for p in item.split(",") if p)
    if not paths:
        default_events = os.environ.get("KATA_EVENTS")
        if not default_events:
            here = os.path.dirname(os.path.abspath(__file__))
            for rel in (os.path.join("..", "policies", "models.json"), os.path.join("..", "profiles.json")):
                try:
                    with open(os.path.normpath(os.path.join(here, rel)), encoding="utf-8") as fh:
                        default_events = json.load(fh).get("measurement", {}).get("eventsFile")
                    if default_events:
                        break
                except (OSError, ValueError):
                    continue
        paths = [os.path.expanduser(default_events or "~/.local/state/kata/events.jsonl")]
    events = []
    for path in paths:
        events.extend(load_events(os.path.expanduser(path)))
    # kata イベントと agent-runs の双方に残る同じ実行 (harness・時刻・使用量が完全一致) は片方だけ数える。
    def run_key(ev):
        usage = ev.get("usage") or {}
        return (ev.get("harness"), ev.get("started_at"), ev.get("finished_at"),
                ev.get("model") or ev.get("requested_model"),
                usage.get("input_tokens"), usage.get("output_tokens"))
    from collections import Counter
    kata_keys = Counter(run_key(e) for e in events)
    for rec in load_agent_runs(os.path.expanduser(args.agent_runs)):
        key = run_key(rec)
        if kata_keys.get(key, 0) > 0:
            kata_keys[key] -= 1
            continue
        events.append(rec)

    agg = aggregate(events)
    notes = []
    if not events:
        notes.append("no events found (events files and agent-runs are empty or missing)")
    agg["notes"] = notes
    any_missing_reasoning = any(
        field.get("reasoning_tokens") is None
        for bucket_name in ("by_harness", "by_model", "by_context_mode")
        for field in agg[bucket_name].values()
    )
    agg["unavailable"] = ["reasoning_tokens where no measured value exists"] if any_missing_reasoning else []

    if args.compare:
        modes = [m.strip() for m in args.compare.split(",") if m.strip()]
        deduped = dedup([{**e, "usage": norm_usage(e.get("usage"))} for e in events])
        comparisons = {}
        for mode in modes:
            evs = [e for e in deduped if e.get("context_mode") == mode or e.get("config") == mode]
            totals, _, unavailable = token_totals(evs)
            comparisons[mode] = {
                "runs": len({e.get("run_id") for e in evs if e.get("run_id")}),
                "input_tokens": totals["input_tokens"],
                "output_tokens": totals["output_tokens"],
                "reasoning_tokens": totals["reasoning_tokens"],
                "total_tokens": totals["total_tokens"],
                "unavailable_runs": unavailable,
                "review_gate": review_stats(evs),
            }
        agg["comparisons"] = comparisons

    if args.format == "text":
        print(f"events: {agg['events']}")
        for task_id, t in sorted(agg["tasks"].items()):
            print(f"task {task_id}: runs={t['runs']} input={t['tokens']['input']} "
                  f"review_first_pass={t['review_gate']['first_pass_rate']}")
        for mode, comp in (agg.get("comparisons") or {}).items():
            print(f"{mode}: runs={comp['runs']} input={comp['input_tokens']} "
                  f"review_first_pass={comp['review_gate']['first_pass_rate']}")
        for mode in agg["by_context_mode"]:
            print(f"context {mode}: input={agg['by_context_mode'][mode]['input_tokens']}")
        if notes:
            print(f"notes: {notes[0]}")
        return 0

    print(json.dumps(agg, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
