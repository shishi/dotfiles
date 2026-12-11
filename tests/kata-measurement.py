#!/usr/bin/env python3
"""kata-record.py と kata-usage.py の計測テスト。

合成イベントで、二重集計の防止・review-gate 初回通過率・full/scoped 比較・
取得不能な指標の区別を確認する。LLM は起動しない。
"""

import json
import os
import subprocess
import sys
import tempfile

record_py, usage_py = sys.argv[1], sys.argv[2]
failures = []


def check(label, cond, detail=""):
    if cond:
        print(f"ok: {label}")
    else:
        failures.append(label)
        print(f"NG: {label} {detail}")


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


tmp = tempfile.mkdtemp()
events = os.path.join(tmp, "events.jsonl")

base = {
    "harness": "claude",
    "model": "opus",
    "reasoning": "high",
    "kata_version": "0.1.0",
    "upstream_commit": "ee0b0d82edfc0b352f78943a4703b7866d0f98e6",
    "context_mode": "scoped",
    "playbook": "feature",
    "skills": ["kata-mode", "no-comments"],
    "started_at": 1760000000,
    "finished_at": 1760000060,
}

rows = [
    # 親 (cumulative): 同じ run_id の累積値を 2 回送る。二重集計してはいけない。
    {**base, "task_id": "t1", "run_id": "r1", "session_id": "s1", "status": "done",
     "usage": {"input_tokens": 1000, "output_tokens": 200, "cached_input_tokens": 300,
               "reasoning_tokens": 50, "source": "measured", "kind": "cumulative"},
     "review_gate": {"attempt": 1, "spec": "pass", "correctness": "pass"}},
    {**base, "task_id": "t1", "run_id": "r1", "session_id": "s1", "status": "done",
     "usage": {"input_tokens": 1600, "output_tokens": 320, "cached_input_tokens": 300,
               "reasoning_tokens": 80, "source": "measured", "kind": "cumulative"},
     "review_gate": {"attempt": 1, "spec": "pass", "correctness": "pass"},
     "prompt": "secret-prompt-text", "code": "secret-code-text"},
    # 子 (別 run_id): 親とは別に数える。
    {**base, "task_id": "t1", "run_id": "r2", "parent_run_id": "r1", "session_id": "s2",
     "status": "done", "steps": ["implement"],
     "usage": {"input_tokens": 400, "output_tokens": 100, "cache_read_input_tokens": 40, "source": "measured", "kind": "incremental"}},
    # full モードの別タスク。review-gate は初回不合格で 1 回修正。
    {**base, "task_id": "t2", "run_id": "r3", "session_id": "s3", "status": "done",
     "harness": "codex", "model": "astra-x", "context_mode": "full", "playbook": "bug-fix",
     "usage": {"input_tokens": 5000, "output_tokens": 900, "source": "measured", "kind": "incremental"},
     "review_gate": {"attempt": 1, "spec": "fail", "correctness": "pass"}, "retries": 1},
    {**base, "task_id": "t2", "run_id": "r3", "session_id": "s3", "status": "done",
     "harness": "codex", "model": "astra-x", "context_mode": "full", "playbook": "bug-fix",
     "usage": {"input_tokens": 5000, "output_tokens": 900, "source": "measured", "kind": "incremental"},
     "review_gate": {"attempt": 2, "spec": "pass", "correctness": "pass"}, "retries": 1},
    # トークン取得不能なタスク。
    {**base, "task_id": "t3", "run_id": "r4", "session_id": "s4", "status": "blocked",
     "usage": {"source": "unavailable", "kind": "incremental"}},
]

for row in rows:
    proc = run([sys.executable, record_py, "--file", events], input=json.dumps(row))
    if proc.returncode != 0:
        check("kata-record accepts event", False, proc.stderr)
        sys.exit(1)

raw = open(events, encoding="utf-8").read()
lines = [json.loads(x) for x in raw.splitlines() if x.strip()]
check("kata-record writes one JSON line per event", len(lines) == len(rows))
check("kata-record strips prompt/code bodies",
      "secret-prompt-text" not in raw and "secret-code-text" not in raw and
      all("prompt" not in x and "code" not in x for x in lines))
check("kata-record fills duration", lines[0].get("duration_seconds") == 60, str(lines[0].get("duration_seconds")))

# 既存の agent-runs 形式 (agent-run-record.sh の出力) も読めること。
runs_dir = os.path.join(tmp, "agent-runs")
os.makedirs(runs_dir)
with open(os.path.join(runs_dir, "run-fixture"), "w", encoding="utf-8") as fh:
    json.dump({
        "provider": "codex", "requested_model": "m1", "effort": "xhigh", "role": "explore",
        "started_at": 1760000000, "finished_at": 1760000030, "duration_seconds": 30,
        "exit_code": 0, "task_status": "done",
        "usage": {"input_tokens": 700, "output_tokens": 70, "cached_input_tokens": 0},
    }, fh)

proc = run([sys.executable, usage_py, "--events", events, "--agent-runs", runs_dir,
            "--compare", "scoped,full"])
check("kata-usage runs", proc.returncode == 0, proc.stderr[-2000:])
agg = json.loads(proc.stdout)

t1 = agg["tasks"]["t1"]
check("cumulative duplicate is not double counted",
      t1["tokens"]["input"] == 1600 + 400, str(t1["tokens"]))
check("parent and child runs both counted", t1["runs"] == 2, str(t1["runs"]))
check("review-gate first-pass rate scoped task", t1["review_gate"]["first_pass_rate"] == 1.0,
      str(t1["review_gate"]))

t2 = agg["tasks"]["t2"]
check("review-gate first-pass rate is 0 after first fail",
      t2["review_gate"]["first_pass_rate"] == 0.0, str(t2["review_gate"]))
check("spec fail rate counted", t2["review_gate"]["spec_fail_rate"] == 0.5, str(t2["review_gate"]))

check("scoped/full comparison present",
      set(agg["comparisons"]) == {"scoped", "full"} and
      agg["comparisons"]["scoped"]["input_tokens"] == 2000 and
      agg["comparisons"]["full"]["input_tokens"] == 10000,
      str(agg.get("comparisons")))

check("agent-runs record is aggregated by harness (exact)",
      agg["by_harness"].get("codex", {}).get("input_tokens") == 700 + 10000,
      str(agg["by_harness"]))

# kata イベント r2 と完全に一致する agent-runs 記録は二重に数えない。
with open(os.path.join(runs_dir, "run-twin"), "w", encoding="utf-8") as fh:
    json.dump({
        "provider": "claude", "requested_model": "opus", "effort": "high", "role": "implement",
        "started_at": 1760000000, "finished_at": 1760000060, "duration_seconds": 60,
        "exit_code": 0, "task_status": "done",
        "usage": {"input_tokens": 400, "output_tokens": 100},
    }, fh)
proc = run([sys.executable, usage_py, "--events", events, "--agent-runs", runs_dir])
agg_twin = json.loads(proc.stdout)
check("cross-source twin record is counted once",
      agg_twin["by_harness"].get("claude", {}).get("input_tokens") == 2000,
      str(agg_twin["by_harness"].get("claude")))

check("cache read tokens are kept", agg["tasks"]["t1"]["tokens"].get("cache_read") == 40,
      str(agg["tasks"]["t1"]["tokens"]))
check("run retries counted once per run", agg["tasks"]["t2"]["retries"] == 1,
      str(agg["tasks"]["t2"]["retries"]))
check("skill/playbook buckets are attributed estimates",
      agg["by_skill"]["no-comments"]["token_source"] == "estimated" and
      agg["by_playbook"]["bug-fix"]["token_source"] == "estimated", str(agg["by_skill"]))

# pooled comparison: first-pass rate is per task, not first-event-wins.
pooled = os.path.join(tmp, "pooled.jsonl")
for task, run_id, spec in (("pa", "rp-a", "fail"), ("pb", "rp-b", "pass")):
    open(pooled, "a", encoding="utf-8").write(json.dumps({
        **base, "task_id": task, "run_id": run_id, "session_id": run_id, "status": "done",
        "usage": {"input_tokens": 10, "source": "measured", "kind": "incremental"},
        "review_gate": {"attempt": 1, "spec": spec, "correctness": "pass"},
    }) + "\n")
proc = run([sys.executable, usage_py, "--events", pooled, "--agent-runs", tmp + "/none", "--compare", "scoped"])
agg2 = json.loads(proc.stdout)
check("pooled first-pass rate averages tasks (0.5)",
      agg2["comparisons"]["scoped"]["review_gate"]["first_pass_rate"] == 0.5,
      str(agg2["comparisons"]["scoped"]["review_gate"]))

# kata-record: nested bodies are dropped; config enabled/eventsFile are honoured.
layout = os.path.join(tmp, "layout")
os.makedirs(os.path.join(layout, "scripts"))
with open(os.path.join(layout, "scripts", "kata-record.py"), "w", encoding="utf-8") as fh:
    fh.write(open(record_py, encoding="utf-8").read())
custom_events = os.path.join(tmp, "custom-events.jsonl")
with open(os.path.join(layout, "profiles.json"), "w", encoding="utf-8") as fh:
    json.dump({"measurement": {"enabled": True, "eventsFile": custom_events}}, fh)
proc = run([sys.executable, os.path.join(layout, "scripts", "kata-record.py")],
           input=json.dumps({**base, "task_id": "tx", "run_id": "rx", "session_id": "sx",
                             "config": {"prompt": "leak-me-now"},
                             "skills": ["ok-skill", "y" * 100]}))
check("kata-record honours configured eventsFile", proc.returncode == 0 and os.path.exists(custom_events), proc.stderr)
if os.path.exists(custom_events):
    written = open(custom_events, encoding="utf-8").read()
    rec = json.loads(written.strip())
    check("kata-record drops nested prompt bodies and long list items",
          "leak-me-now" not in written and "config" not in rec and rec.get("skills") == ["ok-skill"], written[:400])
with open(os.path.join(layout, "profiles.json"), "w", encoding="utf-8") as fh:
    json.dump({"measurement": {"enabled": False, "eventsFile": custom_events}}, fh)
before = open(custom_events, encoding="utf-8").read()
proc = run([sys.executable, os.path.join(layout, "scripts", "kata-record.py")],
           input=json.dumps({**base, "task_id": "ty", "run_id": "ry", "session_id": "sy"}))
check("kata-record disabled is a no-op", proc.returncode == 0 and open(custom_events, encoding="utf-8").read() == before, proc.stderr)

check("unavailable tokens are not reported as measured zero",
      agg["tasks"]["t3"]["tokens"]["input"] is None and
      agg["tasks"]["t3"]["tokens"]["source"] == "unavailable", str(agg["tasks"]["t3"]["tokens"]))

check("skill/playbook aggregation present",
      agg["by_skill"].get("no-comments", {}).get("runs") == 4 and
      agg["by_playbook"].get("bug-fix", {}).get("runs") == 1, str(agg.get("by_skill")))

proc = run([sys.executable, usage_py, "--events", events, "--format", "text"])
check("kata-usage text format runs", proc.returncode == 0 and "scoped" in proc.stdout, proc.stderr[-500:])

print(f"FAILURES={len(failures)}")
sys.exit(1 if failures else 0)
