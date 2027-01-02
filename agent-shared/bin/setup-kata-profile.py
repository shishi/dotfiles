import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
CLAUDE_MARKETS = ("kata-local", "pstack-local")
CLAUDE_PLUGINS = ("kata@kata-local", "pstack@pstack-local", "pstack@cursor-plugins")
CODEX_LEGACY = {
    "plugins": ("kata@kata-codex", "pstack@pstack-codex"),
    "marketplaces": ("kata-codex", "pstack-codex"),
}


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
    if changed:
        return (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode()
    return previous


def remove_claude_entries(previous, fields):
    if previous is None:
        return previous
    settings = json.loads(previous)
    changed = False
    for field, names in fields.items():
        entries = settings.get(field, {}) if field else settings
        for name in names:
            if name in entries:
                del entries[name]
                changed = True
    if changed:
        return (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode()
    return previous


def pstack_only(settings, plugins):
    sources = []
    for path in [*settings, plugins / "known_marketplaces.json", plugins / "installed_plugins.json"]:
        if not path.exists():
            continue
        data = json.loads(path.read_bytes())
        names = data.get("enabledPlugins", data.get("plugins", data))
        if any(name.endswith("@cursor-plugins") and name not in CLAUDE_PLUGINS for name in names):
            return False
        marketplaces = data.get("extraKnownMarketplaces", data)
        if "cursor-plugins" in marketplaces:
            sources.append(marketplaces["cursor-plugins"].get("source", {}))
    return bool(sources) and all(
        source.get("repo") == "cursor/plugins"
        and set(source.get("sparsePaths", [])) == {".claude-plugin", "harness/pstack"}
        for source in sources
    )


def migrate_claude(profile):
    plugins = profile / "plugins"
    settings = [profile / "settings.json", profile / "settings.local.json"]
    markets = CLAUDE_MARKETS
    if pstack_only(settings, plugins):
        markets += ("cursor-plugins",)
    for name in ("kata-models.md", "pstack-models.md"):
        archive(profile, profile / "rules" / name)
    for market in markets:
        archive(profile, plugins / "marketplaces" / market)
    fields = {"enabledPlugins": CLAUDE_PLUGINS, "extraKnownMarketplaces": markets}
    for path in settings:
        update_file(path, lambda old: remove_claude_entries(old, fields))
    update_file(plugins / "installed_plugins.json",
                lambda old: remove_claude_entries(old, {"plugins": CLAUDE_PLUGINS, None: CLAUDE_PLUGINS}))
    update_file(plugins / "known_marketplaces.json",
                lambda old: remove_claude_entries(old, {None: markets}))
    for market in CLAUDE_MARKETS:
        archive(profile, plugins / "cache" / market)
    archive(profile, plugins / "cache/cursor-plugins/pstack")


def archive(profile, path):
    if not (path.exists() or path.is_symlink()):
        return
    destination = Path(tempfile.mkdtemp(prefix=".retired-plugins-", dir=profile))
    target = destination.joinpath(*path.relative_to(profile).parts[1:])
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(path, target)


def remove_inline_entry(statement, name, expected):
    import tomllib

    for key in re.finditer(r"""([{,])\s*["']?""" + re.escape(name) + r"""["']?\s*[.=]""", statement):
        for end in re.finditer(r"[,}]", statement[key.end():]):
            stop = key.end() + end.start()
            if statement[stop] == ",":
                candidate = statement[:key.start() + 1] + statement[stop + 1:]
            else:
                candidate = statement[:key.start()] + statement[stop:]
            try:
                if tomllib.loads(candidate) == expected:
                    return candidate
            except tomllib.TOMLDecodeError:
                continue
    raise ValueError("setup.sh: cannot remove " + name)


def toml_statements(text):
    import tomllib

    statement = ""
    for line in text.splitlines(keepends=True):
        statement += line
        try:
            data = tomllib.loads(statement)
        except tomllib.TOMLDecodeError:
            continue
        yield statement, data
        statement = ""


def legacy_keys(data):
    for field, names in CODEX_LEGACY.items():
        for name in names:
            if name in data.get(field, {}):
                yield field, name


def remove_codex_entries(previous):
    if previous is None:
        return previous
    import tomllib

    text = previous.decode()
    expected = tomllib.loads(text)
    removed = list(legacy_keys(expected))
    if not removed:
        return previous
    for field, name in removed:
        del expected[field][name]

    output = []
    section = None
    skip = False
    for statement, data in toml_statements(text):
        if statement.lstrip().startswith("["):
            section = next(iter(data))
            skip = any(legacy_keys(data))
        elif section is None:
            for field, name in legacy_keys(data):
                del data[field][name]
                statement = remove_inline_entry(statement, name, data) if data[field] else ""
        elif data.keys() & CODEX_LEGACY.get(section, ()):
            continue
        if not skip or statement.lstrip().startswith("#"):
            output.append(statement)
    result = "".join(output)
    parsed = tomllib.loads(result)
    for data in (parsed, expected):
        for field in CODEX_LEGACY:
            if data.get(field) == {}:
                del data[field]
    if parsed != expected:
        raise ValueError("setup.sh: unrelated Codex settings changed")
    return result.encode()


def main():
    host, directory = sys.argv[1:]
    profile = Path(directory)
    filename = "settings.json" if host == "claude" else "hooks.json"
    if host == "codex":
        for config in (profile / "config.toml", *profile.glob("*.config.toml")):
            update_file(config, remove_codex_entries)
        for market in CODEX_LEGACY["marketplaces"]:
            archive(profile, profile / "plugins/cache" / market)
            archive(profile, profile / ".tmp/marketplaces" / market)
    else:
        migrate_claude(profile)
    settings = profile / filename
    if profile.resolve() == (Path.home() / ("." + host)).resolve():
        return
    if settings.exists() and settings.samefile(REPO / host / filename):
        return
    update_file(settings, lambda previous: update_hooks(previous, host, filename))


if __name__ == "__main__":
    main()
