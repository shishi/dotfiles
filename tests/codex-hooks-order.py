"""codex/hooks.json の各イベントで、何番目のグループにどの hook があるかを固定する。使い方: python3 tests/codex-hooks-order.py

Codex は hook の信頼を登録の位置 (hooks.json:<イベント>:<グループ>:<handler>) で覚える。空のグループを消すなどして
hook の位置がずれると、利用者が /hooks でその hook を信頼し直すまで動かない。
意図して並びを変えたときは、信頼し直しが要ることを利用者に伝え、EXPECTED を直す。
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "PostToolUse": [["outward-write-readback.sh"], ["task-monitor.sh"], ["task-monitor.sh"],
                    ["task-monitor.sh"], ["task-monitor.sh"]],
    "PreToolUse": [["pre-tool-use.sh"], ["task-monitor.sh"]],
    "SessionStart": [["inject-memory.sh"], ["herdr-skill-nudge.sh"], ["kata-entry.sh"], [],
                     ["compaction-recovery.sh"]],
    "Stop": [["task-monitor.sh"]],
    "SubagentStart": [["task-monitor.sh"]],
    "SubagentStop": [["task-monitor.sh"]],
    "UserPromptSubmit": [["inject-memory.sh"], ["skill-check-note.sh"]],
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
if not snapshot.is_file():
    sys.exit(f"NG: missing hook command and matcher snapshot: {snapshot.name}")
if json.loads(snapshot.read_text(encoding="utf-8")) != json.loads(json.dumps(detail)):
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
