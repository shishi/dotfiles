import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


SETTINGS_FILES = {
    "herdr-app/settings.linux.json",
    "herdr-app/settings.macos.json",
    "herdr-app/settings.windows.json",
}
DEVICE_KEYS = ("wsl", "core", "worktrees")
DEVICE_SOUNDS = ("done", "blocked")


def read_settings(data):
    settings = json.loads(data)
    if not isinstance(settings, dict):
        raise ValueError("expected a JSON object")
    return settings


def encode(settings):
    return (json.dumps(settings, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def split_settings(settings):
    shared = dict(settings)
    device = {key: shared.pop(key) for key in DEVICE_KEYS if key in shared}
    if isinstance(shared.get("sounds"), dict):
        sounds = dict(shared["sounds"])
        device_sounds = {key: sounds.pop(key) for key in DEVICE_SOUNDS if key in sounds}
        if device_sounds:
            device["sounds"] = device_sounds
            if sounds:
                shared["sounds"] = sounds
            else:
                del shared["sounds"]
    return shared, device


def git(*args):
    return subprocess.run(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def snapshot_path(path):
    git_dir = git("rev-parse", "--absolute-git-dir")
    if git_dir.returncode != 0:
        raise ValueError("could not find the working tree's Git directory")
    return Path(os.fsdecode(git_dir.stdout.rstrip(b"\r\n"))) / "herdr-settings" / path.name


def read_file(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def save_device(path, original, device):
    # hash-object --path などの入力も clean を通るため、作業ファイルが一致するときだけ控える。
    if read_file(path) != original:
        return
    snapshot = snapshot_path(path)
    if not device:
        if read_file(path) == original:
            snapshot.unlink(missing_ok=True)
        return
    data = encode(device)
    if read_file(snapshot) == data:
        return
    snapshot.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=snapshot.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        if read_file(path) == original:
            os.replace(temporary, snapshot)
    finally:
        Path(temporary).unlink(missing_ok=True)


def clean(path, original, settings):
    shared, device = split_settings(settings)
    save_device(path, original, device)
    return encode(shared) if device else original


def smudge(path, original, settings):
    shared, incoming_device = split_settings(settings)
    current = read_file(path)
    if current is not None:
        _, device = split_settings(read_settings(current))
    else:
        snapshot = read_file(snapshot_path(path))
        device = read_settings(snapshot) if snapshot is not None else {}
    if not device and not incoming_device:
        return original
    device_sounds = device.pop("sounds", {})
    if device_sounds:
        shared_sounds = shared.get("sounds", {})
        if isinstance(shared_sounds, dict):
            shared["sounds"] = {**shared_sounds, **device_sounds}
    shared.update(device)
    return encode(shared)


def main():
    mode, name = sys.argv[1:]
    if name not in SETTINGS_FILES:
        raise ValueError("unexpected Herdr settings path")
    original = sys.stdin.buffer.read()
    settings = read_settings(original)
    path = Path(name)
    filters = {"clean": clean, "smudge": smudge}
    sys.stdout.buffer.write(filters[mode](path, original, settings))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        sys.exit(f"Herdr settings filter: {error}")
