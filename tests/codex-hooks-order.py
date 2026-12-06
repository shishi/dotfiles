"""codex/hooks.json の各イベントで、何番目のグループにどの hook があるかを固定する。使い方: python3 tests/codex-hooks-order.py

Codex は hook の信頼を登録の位置 (hooks.json:<イベント>:<グループ>:<handler>) で覚える。グループの位置がずれると、
利用者が /hooks で既存の hook を信頼し直すまで動かない。herdr のインストーラーは空のグループを消し、herdr の組を
末尾以外に置くことがあるので、取り込んだ後もこの並びを保つ (docs/agents.md「旧 Herdr の連携 hook」)。
意図して並びを変えたときは、信頼し直しが要ることを利用者に伝え、EXPECTED を直す。
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "PostToolUse": [["outward-write-readback.sh"], ["task-monitor-codex.sh"], ["task-monitor-codex.sh"],
                    ["task-monitor-codex.sh"], ["task-monitor-codex.sh"]],
    "PreToolUse": [["task-monitor-codex.sh"], ["task-monitor-codex.sh"]],
    "SessionStart": [["inject-memory.sh"], ["herdr-skill-nudge.sh"], [], ["codex-review-policy.sh"],
                     ["compaction-recovery.sh"], ["herdr-agent-state.sh"]],
    "Stop": [["task-monitor-codex.sh"]],
    "SubagentStart": [["task-monitor-codex.sh"]],
    "SubagentStop": [["task-monitor-codex.sh"]],
    "UserPromptSubmit": [["inject-memory.sh"], ["task-monitor-codex.sh"]],
}


def script(command):
    for word in command.split():
        if word.endswith(".sh"):
            return os.path.basename(word.strip("'\""))
    return command


root = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
hooks = json.loads((root / "codex/hooks.json").read_text(encoding="utf-8"))["hooks"]
actual = {event: [[script(h.get("command", "")) for h in group.get("hooks", [])] for group in groups]
          for event, groups in hooks.items()}
# スクリプトの名前だけでなく、引数と matcher も含めて位置を固定する
detail = {event: [(group.get("matcher"), [[h.get("command"), h.get("commandWindows")] for h in group.get("hooks", [])])
                  for group in groups]
          for event, groups in hooks.items()}
snapshot = Path(__file__).with_suffix(".snapshot.json")
if snapshot.exists() and json.loads(snapshot.read_text(encoding="utf-8")) != json.loads(json.dumps(detail)):
    print("NG: a hook command or matcher changed at some position; compare with", snapshot.name)
    print("hook positions changed; Codex users must re-trust the moved hooks in /hooks. Update the snapshot only on purpose.")
    sys.exit(1)
problems = []
for event in sorted(set(EXPECTED) | set(actual)):
    if actual.get(event) != EXPECTED.get(event):
        problems.append(f"{event}: expected {EXPECTED.get(event)}, found {actual.get(event)}")
for problem in problems:
    print("NG:", problem)
if problems:
    print("hook positions changed; Codex users must re-trust the moved hooks in /hooks. Update EXPECTED only on purpose.")
    sys.exit(1)
print("ok: codex/hooks.json keeps its hook positions")
