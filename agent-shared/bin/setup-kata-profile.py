import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
CLAUDE_PLUGIN = "kata@kata-local"


def update_file(path, transform):
    path = path.resolve()
    previous = path.read_bytes() if path.exists() else None
    updated = transform(previous)
    if updated == previous:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
        replacement = Path(temporary) / path.name
        replacement.write_bytes(updated)
        if previous is not None:
            shutil.copymode(path, replacement)
        if (path.read_bytes() if path.exists() else None) != previous:
            raise RuntimeError(f"{path} changed during setup")
        os.replace(replacement, path)


def update_hooks(previous, host, filename):
    settings = json.loads(previous) if previous is not None else {}
    command = f"bash ~/.agent-shared/hooks/kata-entry.sh {host}"
    source = json.loads((REPO / host / filename).read_bytes())
    entry = next(group for group in source["hooks"]["SessionStart"]
                 if any(hook.get("command") == command for hook in group["hooks"]))
    groups = settings.setdefault("hooks", {}).setdefault("SessionStart", [])
    entry["matcher"] = "startup|resume|clear|compact"
    managed = {command}
    if host == "claude":
        hook = next(hook for hook in entry["hooks"] if hook.get("command") == command)
        entry["hooks"] = [dict(hook, command=f"{command} {part}") for part in (1, 2)]
        managed.update(hook["command"] for hook in entry["hooks"])
    changed = False
    registered = False
    for group in groups[:]:
        if group == entry and not registered:
            registered = True
            continue
        hooks = group["hooks"]
        kept = [hook for hook in hooks if hook.get("command") not in managed]
        if kept != hooks:
            changed = True
            if kept:
                group["hooks"] = kept
            else:
                groups.remove(group)
    if not registered:
        groups.append(entry)
        changed = True
    if host == "claude":
        plugins = settings.get("enabledPlugins", {})
        if plugins.get(CLAUDE_PLUGIN) is True:
            plugins[CLAUDE_PLUGIN] = False
            changed = True
    if changed:
        return (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode()
    return previous


def disable_codex_plugin(previous):
    if previous is None:
        return previous
    import tomllib

    text = previous.decode()
    expected = tomllib.loads(text)
    plugin = expected.get("plugins", {}).get("kata@kata-codex", {})
    if plugin.get("enabled") is not True:
        return previous
    plugin["enabled"] = False
    for match in re.finditer(r"=[ \t]*(true)\b", text):
        start, end = match.span(1)
        candidate = text[:start] + "false" + text[end:]
        try:
            parsed = tomllib.loads(candidate)
        except tomllib.TOMLDecodeError:
            continue
        if parsed == expected:
            return candidate.encode()
    raise ValueError("setup.sh: could not disable kata@kata-codex in config.toml")


def main():
    host, directory = sys.argv[1:]
    profile = Path(directory)
    filename = "settings.json" if host == "claude" else "hooks.json"
    if host == "codex":
        update_file(profile / "config.toml", disable_codex_plugin)
    settings = profile / filename
    if settings.exists() and settings.samefile(REPO / host / filename):
        return
    update_file(settings, lambda previous: update_hooks(previous, host, filename))


if __name__ == "__main__":
    main()
