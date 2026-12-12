"""Check the installed formats without starting any agent or loading user configuration."""
import json
import re
import sys
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[2]


def read(path):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError(f"{path}: duplicate key")
        return dict(pairs)
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def commands(config):
    for group in [config] if "hooks" in config else config.values():
        if group.get("enabled") is False:
            continue
        for event, entries in group.get("hooks", group).items():
            if event == "enabled":
                continue
            for entry in entries:
                key = event + (":" + entry["matcher"] if entry.get("matcher") else "")
                for handler in entry.get("hooks", [entry]):
                    if handler.get("type") == "command":
                        yield key, handler["command"]


def check_paths(path, source, owner, home):
    for prefix, dep in re.findall(r"(\.\./|/\.)([\w-]+(?:/[\w-]+)*?)/(?:hooks|plugin|memory)\b", source):
        allowed = (owner, "agent-shared") if prefix == "../" else (home[1:], "agent-shared")
        if dep not in allowed:
            raise ValueError(f"{path}: dependency on {dep}")


def check(path, catalog, spec, home):
    product = path.parent.parent
    features = spec["features"]
    check_paths(path, json.dumps(spec), product.name, home)
    if features.keys() != catalog.keys():
        raise ValueError(f"{product.name}: {features.keys() ^ catalog.keys()}")
    for helper in spec.get("helpers", []):
        if not (path.parent / helper).is_file():
            raise ValueError(f"{product.name}: missing {helper}")
    if "adapter" in spec and not (path.parent / Path(spec["adapter"]).name).is_file():
        raise ValueError(f"{product.name}: missing {spec['adapter']}")
    expected = set()
    native = spec.get("native", {})
    for tool, events in native.items():
        expected.update((event, tool) for event in events)
    for name, routes in features.items():
        if isinstance(routes, dict):
            if len(routes) != 1 or not (routes.keys() & {"unsupported", "native", "inapplicable"}) or not all(routes.values()):
                raise ValueError(f"{product.name}: {name}")
            if "native" in routes and routes["native"] not in native:
                raise ValueError(routes["native"])
            continue
        if not isinstance(routes, list) or not routes or len(routes) != len(set(routes)):
            raise ValueError(f"{product.name}: {name}")
        for route in routes:
            if "plugin" in spec:
                expected.add(route)
            else:
                event, _, args = route.partition(" ")
                script = spec.get("adapter", "~/.agent-shared/hooks/" + catalog[name])
                expected.add((event, f"bash {script} {args}".rstrip()))
    if "plugin" in spec:
        source = (product / spec["plugin"]).read_text(encoding="utf-8")
        actual = Counter(re.findall(r'ctx\.\w+\.hook\("([^"]+)"', source))
    else:
        actual = Counter()
        for key, command in commands(read(product / spec["config"])):
            check_paths(path, command, product.name, home)
            for tool in native:
                if command.startswith("command -v " + tool + " "):
                    command = tool
                    break
            actual[key, command] += 1
    if actual != Counter(expected):
        raise ValueError(f"{product.name}: missing {Counter(expected) - actual}, extra {actual - Counter(expected)}")
    print(f"{product.name}: {len(actual)} registrations")


def main():
    catalog = read(root / "agent-shared/hooks.json")
    for file in catalog.values():
        if not (root / "agent-shared/hooks" / file).is_file():
            raise ValueError(file)
    products = set(root.glob("*/hooks/capabilities.json"))
    for config in [*root.glob("*/hooks.json"), *root.glob("*/settings.json"), *root.glob("*/plugin/shared-hooks.js")]:
        if config.parent.name == "agent-shared":
            continue
        if config.name == "settings.json" and "hooks" not in read(config):
            continue
        directory = config.parent.parent if config.suffix == ".js" else config.parent
        if directory / "hooks/capabilities.json" not in products:
            raise ValueError(f"{directory.name}: missing capabilities.json")
    homes = {root / "agent-shared": ".agent-shared"}
    for path in sorted(products):
        spec = read(path)
        directory = path.parent.parent
        home = spec.get("home", "." + directory.name)
        if home in homes.values() or not re.fullmatch(r"\.[\w-]+(?:/[\w-]+)*", home):
            raise ValueError(f"{directory.name}: invalid or duplicate home {home}")
        homes[directory] = home
        check(path, catalog, spec, home)
    for directory, home in homes.items():
        for folder in ("hooks", "plugin"):
            for file in (directory / folder).rglob("*"):
                if file.suffix not in (".py", ".sh", ".js", ".ps1") or ".test." in file.name:
                    continue
                check_paths(file, file.read_text(encoding="utf-8"), directory.name, home)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, TypeError) as error:
        sys.exit(str(error))
