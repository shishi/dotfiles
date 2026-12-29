"""Keep CLI-generated settings local to the checkout linked from Antigravity."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


HOME = Path(os.environ["HOME"])
LIVE = HOME / ".gemini/antigravity-cli/settings.json"
WORKTREE = Path("antigravity/settings.json")
STATE = Path(os.environ.get("XDG_STATE_HOME") or HOME / ".local/state") / "antigravity-settings/local.json"
# 共通設定から外した sudo の拒否も載せておき、旧端末の稼働設定から restore() で取り除く。
PUBLIC_RULES = {"allow": ("command(git status)",),
                "deny": ("command(sudo)", r"command(regex:(?i)^sudo(\.exe)?(\s+.*)?$)")}


def public_settings(settings):
    public = {}
    if "agentMode" in settings:
        if settings["agentMode"] not in (None, "", "auto", "plan", "accept-edits"):
            raise ValueError("invalid agentMode")
        public["agentMode"] = settings["agentMode"]
    if "toolPermission" in settings:
        if settings["toolPermission"] not in (None, "request-review", "proceed-in-sandbox", "always-proceed", "strict"):
            raise ValueError("invalid toolPermission")
        public["toolPermission"] = settings["toolPermission"]
    if "enableTerminalSandbox" in settings:
        if settings["enableTerminalSandbox"] is not None and not isinstance(settings["enableTerminalSandbox"], bool):
            raise ValueError("invalid enableTerminalSandbox")
        public["enableTerminalSandbox"] = settings["enableTerminalSandbox"]
    if "permissions" in settings:
        permissions = settings["permissions"]
        if permissions is None:
            public["permissions"] = None
            return public
        if not isinstance(permissions, dict):
            raise ValueError("invalid permissions")
        rules = {}
        for key, shared in PUBLIC_RULES.items():
            if key in permissions:
                entries = permissions[key]
                if entries is None:
                    rules[key] = None
                    continue
                if not isinstance(entries, list) or not all(isinstance(x, str) for x in entries):
                    raise ValueError("invalid permission list")
                public_entries = [entry for entry in entries if entry in shared]
                # 端末固有のルールしかない一覧は、空の一覧として Git に載せない。
                if public_entries or not entries:
                    rules[key] = public_entries
        if rules or not permissions:
            public["permissions"] = rules
    return public


def restore(public, saved):
    result = {key: value for key, value in saved.items()
              if key not in ("agentMode", "toolPermission", "enableTerminalSandbox", "permissions")}
    result.update(public)
    incoming = public.get("permissions") or {}
    permissions = dict(incoming)
    previous = saved.get("permissions")
    for key, entries in (previous if isinstance(previous, dict) else {}).items():
        if key not in PUBLIC_RULES:
            permissions.setdefault(key, entries)
            continue
        # Git 側で削除した共通ルールは戻さず、端末固有のルールを元の順番に戻す。
        if isinstance(entries, list) and all(isinstance(entry, str) for entry in entries):
            merged = list(incoming.get(key) or [])
            for index, entry in enumerate(entries):
                if entry not in PUBLIC_RULES[key] and entry not in (incoming.get(key) or []):
                    merged.insert(index, entry)
            if merged:
                permissions[key] = merged
    if permissions:
        result["permissions"] = permissions
    return result


def read(path):
    with path.open(encoding="utf-8") as stream:
        return read_object(stream)


def read_object(stream):
    data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def write(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(encode(data))
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def encode(settings):
    return (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def location(path):
    # Windows では、リンク先のファイルが無い間 (checkout 中) は短縮名が残る。フォルダーを展開して比べる。
    path = path.resolve()
    return path.parent.resolve() / path.name


def install(memory, state, live_checkout):
    current = read(WORKTREE)
    managed = current
    if live_checkout:
        # リンク後は CLI が作業ツリーの共通設定も上書きできる。
        index = subprocess.run(["git", "show", ":" + WORKTREE.as_posix()], capture_output=True)
        if index.returncode == 0:
            managed = json.loads(index.stdout)
        elif "public" in state:
            managed = state["public"]
    saved = current if live_checkout or not state else state["settings"]
    live_path = location(LIVE).as_posix()
    worktree_path = location(WORKTREE).as_posix()
    managed_paths = state.get("managedPaths", {state.get("managedPath"): state.get("memoryRule")})
    grants = {}
    old_rule = state.get("memoryRule")
    if LIVE.is_file():
        if not live_checkout:
            saved = read(LIVE)
        old_rule = managed_paths.get(live_path)
        if old_rule:
            grants[live_path] = old_rule
    public = public_settings(managed)
    settings = restore(public, saved)
    rule = "write_file(" + Path(memory).resolve().as_posix() + ")" if memory else None
    permissions = settings.get("permissions") or {}
    allow = permissions.get("allow") or []
    if old_rule and old_rule != rule and old_rule in allow:
        allow.remove(old_rule)
    if rule and rule not in allow:
        allow.append(rule)
        permissions["allow"] = allow
        settings["permissions"] = permissions
        old_rule = rule
    if settings != current:
        write(WORKTREE, settings)
    grants[worktree_path] = rule if rule == old_rule else None
    write(STATE, {"managedPaths": grants, "memoryRule": grants[worktree_path],
                  "public": public, "settings": settings})


def main():
    mode = sys.argv[1]
    live_checkout = location(LIVE) == location(WORKTREE)
    state = read(STATE) if (live_checkout or mode == "install") and STATE.exists() else {}
    if mode == "install":
        install(sys.argv[2], state, live_checkout)
        return

    settings = read_object(sys.stdin.buffer)
    if mode == "clean":
        result = public_settings(settings)
        # Git は任意の入力にも clean を呼べる。実際の稼働ファイルの内容だけを控える。
        if live_checkout and settings != state.get("settings") and WORKTREE.is_file() and settings == read(WORKTREE):
            state["settings"] = settings
            write(STATE, state)
    elif mode == "smudge":
        result = restore(settings, state["settings"]) if state else settings
    else:
        raise ValueError("unknown filter operation")
    sys.stdout.buffer.write(encode(result))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"antigravity settings filter: {error}")
