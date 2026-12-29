"""Adapt the shared Bash hooks to Antigravity's JSON protocol."""
from contextlib import ExitStack, contextmanager
import hashlib
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys

hooks_dir = Path.home() / ".agent-shared" / "hooks"
sys.path.insert(0, str(hooks_dir / "lib"))
from write_readback import GITHUB_URL, readback_messages


def system_message(text):
    return {"injectSteps": [{"systemMessage": {"systemMessage": text}}]} if text else {}


def run_hook(command, event, cwd=None):
    return subprocess.run(command, input=json.dumps(event), capture_output=True,
                          cwd=cwd, encoding="utf-8", errors="replace")


@contextmanager
def session_file(event, purpose):
    with ExitStack() as files:
        cache = None
        if event["session_id"]:
            key = json.dumps([event["session_id"], event["transcript_path"]]).encode()
            directory = Path.home() / ".cache" / "agent-memory-lookup"
            path = directory / ("agy-" + purpose + "-" + hashlib.sha256(key).hexdigest())
            try:
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                cache = files.enter_context(path.open("a+b", buffering=0))
                cache.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(cache.fileno(), msvcrt.LK_LOCK, 1)
                else:
                    import fcntl
                    fcntl.flock(cache, fcntl.LOCK_EX)
            except OSError as error:
                print(error, file=sys.stderr)
                cache = None
        yield cache


def hook_text(output):
    try:
        data = json.loads(output)
    except ValueError:
        return output
    if isinstance(data, dict):
        details = data.get("hookSpecificOutput")
        message = details.get("additionalContext") if isinstance(details, dict) else None
        return message if isinstance(message, str) else ""
    return output


def transcript_entries(path):
    transcript_path = Path(path or "").expanduser()
    if not transcript_path.is_file():
        return
    with transcript_path.open("rb") as transcript:
        for line in transcript:
            entry = json.loads(line)
            if not isinstance(entry, dict):
                raise ValueError("expected a transcript entry")
            yield entry


def lookup(command, event):
    prompt = event["prompt"]
    if not prompt.strip():
        return {}
    try:
        turn = max((line for line, entry in enumerate(transcript_entries(event["transcript_path"]))
                    if entry.get("type") == "USER_INPUT"), default=None)
    except (OSError, ValueError):
        turn = None
    digest = hashlib.sha256(json.dumps([turn, prompt]).encode()).digest()
    with session_file(event, "lookup") as cache:
        if cache is not None and turn is not None and digest == cache.read():
            return {}
        result = run_hook(command, event)
        if result.returncode:
            error = result.stderr.strip() or "記憶の検索に失敗しました。"
            return {"injectSteps": [{"errorMessage": {"userMessage": error}}],
                    "terminationBehavior": "terminate"}

        note = run_hook([command[0], hooks_dir / "skill-check-note.sh", "antigravity"], event)
        sys.stderr.write(note.stderr)
        context = hook_text(result.stdout)
        if cache is not None and not context.startswith("<personal-memory-warning>"):
            try:
                cache.truncate(0)
                cache.write(digest)
            except OSError:
                pass
        messages = (context, hook_text(note.stdout))
        return system_message("\n".join(text for text in messages if text))


def result_url(payload):
    call_id = payload["toolCall"].get("id")
    step = payload.get("stepIdx")
    try:
        for entry in transcript_entries(payload.get("transcriptPath", "")):
            tool_call = entry.get("toolCall")
            entry_id = entry.get("toolCallId") or entry.get("tool_call_id") or entry.get("id")
            if isinstance(tool_call, dict):
                entry_id = entry_id or tool_call.get("id")
            if call_id and entry_id:
                if call_id != entry_id:
                    continue
            elif step is None or entry.get("step_index", entry.get("stepIdx")) != step:
                continue
            output = [entry[k] for k in ("stdout", "result", "output") if k in entry]
            if isinstance(tool_call, dict):
                output.extend(tool_call[k] for k in ("stdout", "result", "output") if k in tool_call)
            if entry.get("type") == "GENERIC":
                output.append(entry.get("content"))
            urls = set(GITHUB_URL.findall(json.dumps(output)))
            if len(urls) == 1:
                return urls.pop()
    except (OSError, ValueError):
        pass
    return None


def shared_readback(command, event, cwd):
    try:
        result = run_hook(command, event, cwd=cwd or None)
    except OSError as error:
        if cwd and (error.filename == cwd or not os.path.isdir(cwd)):
            return "[readback] 作業ディレクトリに移動できず、送信先を照合できなかった。"
        print(error, file=sys.stderr)
        return "[readback] 照合処理を起動できず、書き込み結果を確認できなかった。"
    sys.stderr.write(result.stderr)
    return hook_text(result.stdout).strip()


def readback(action, command, event, payload):
    message = ""
    if action == "outward-readback-capture":
        args = payload.get("toolCall", {}).get("args", {})
        event["tool_input"] = {"command": args.get("CommandLine", "")}
        event["cwd"] = args.get("Cwd") or event["cwd"]
        notices = readback_messages(event, partial(shared_readback, command), partial(result_url, payload),
                                    failed=bool(payload.get("error")))
        message = "\n".join(notice for notice in notices if notice)
        if not message:
            return {}
    with session_file(event, "readback") as queue:
        if queue is not None:
            if message:
                queue.write((message + "\n").encode())
            else:
                pending = queue.read().decode().rstrip("\n")
                queue.truncate(0)
                return system_message(pending)
    return {}


def main(action, command):
    payload = json.load(sys.stdin.buffer)
    event = {"session_id": payload.get("conversationId", ""),
             "transcript_path": payload.get("transcriptPath", ""), "cwd": payload.get("cwd", "")}
    if action == "memory-lookup":
        event["prompt"] = payload.get("lastUserInput") or ""
        return lookup(command, event)
    if action in ("outward-readback-capture", "outward-readback-emit"):
        try:
            return readback(action, command, event, payload)
        except OSError as error:
            print(error, file=sys.stderr)
            return {}
    # 製品内で委譲された子は、親の会話を起点の ID に持つ。kata の入口は司令塔だけに渡す。
    if action in ("kata-entry", "kata-pending") and (payload.get("rootConversationId") or event["session_id"]) != event["session_id"]:
        return {}
    if action == "kata-pending":
        if not payload.get("fullyIdle") or payload.get("terminationReason") not in ("NO_TOOL_CALL", "TERMINAL_STEP_TYPE"):
            return {}
        result = run_hook(command, event)
        sys.stderr.write(result.stderr)
        text = result.stdout.strip()
        return {"decision": "continue", "reason": text} if text else {}
    result = run_hook(command, event)
    sys.stderr.write(result.stderr)
    return system_message(result.stdout)


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1], sys.argv[2:])))
