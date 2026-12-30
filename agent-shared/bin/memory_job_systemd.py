import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def systemctl(*args, capture=False, check=True):
    return subprocess.run(["systemctl", "--user", *args], check=check, text=True, capture_output=capture)


def state(unit, property_name):
    return systemctl("show", "--property", property_name, "--value", unit, capture=True).stdout.strip()


def quoted(value):
    escaped = (value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
               .replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t"))
    return f'"{escaped}"'


def managed(kind, body):
    digest = hashlib.sha256(body.encode()).hexdigest()
    return f"# dotfiles memory-{kind} sha256={digest}\n{body}"


def legacy_sync(units, script):
    if not all(path.is_file() and not path.is_symlink() for path in units):
        return False
    service, timer = (path.read_text(encoding="utf-8") for path in units)
    if any(content.startswith("# dotfiles memory-") for content in (service, timer)):
        return False
    lines = [line.strip() for line in service.splitlines()]
    commands = [line.partition("=")[2] for line in lines if line.startswith("ExecStart=")]
    if len(commands) != 1 or "Type=oneshot" not in lines or "[Timer]" not in timer.splitlines():
        return False
    args = shlex.split(commands[0].removeprefix(":"))
    if not args:
        return False
    target = args[-1].replace("%h/", str(Path.home()) + "/")
    return target == script and (len(args) == 1 or Path(args[-2]).name.startswith("python"))


def existing(path, kind):
    if path.is_symlink():
        raise ValueError(f"Unexpected symlink: {path}")
    if not path.exists():
        return None
    content = path.read_text(encoding="utf-8")
    if content != managed(kind, content.partition("\n")[2]):
        raise ValueError(f"Unrelated systemd unit: {path}")
    return content


def write_unit(path, content):
    if content is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as file:
        file.write(content)
    try:
        Path(file.name).replace(path)
    finally:
        Path(file.name).unlink(missing_ok=True)


def install(units, current, wanted):
    timer = units[1].name
    if wanted == current:
        return
    active = current[1] is not None and state(timer, "ActiveState") == "active"
    fresh = current == (None, None)
    units[0].parent.mkdir(parents=True, exist_ok=True)
    try:
        for unit, content in zip(units, wanted):
            write_unit(unit, content)
        systemctl("daemon-reload")
        if fresh:
            systemctl("enable", "--now", timer)
        elif active:
            systemctl("restart", timer)
    except (OSError, subprocess.CalledProcessError):
        if fresh:
            systemctl("disable", "--now", timer, check=False)
        for unit, content in zip(units, current):
            write_unit(unit, content)
        systemctl("daemon-reload", check=False)
        if active:
            systemctl("restart", timer, check=False)
        raise


def remove(units, current):
    service, timer = (unit.name for unit in units)
    if current == (None, None):
        return
    timer_active = state(timer, "ActiveState") == "active"
    timer_enabled = state(timer, "UnitFileState") == "enabled"
    systemctl("disable", "--now", timer)
    try:
        if state(service, "ActiveState") not in {"inactive", "failed"}:
            raise ValueError(f"Wait for {service} to finish.")
        for unit in units:
            write_unit(unit, None)
        systemctl("daemon-reload")
    except (ValueError, OSError, subprocess.CalledProcessError):
        for unit, content in zip(units, current):
            write_unit(unit, content)
        systemctl("daemon-reload", check=False)
        if timer_enabled:
            systemctl("enable", timer, check=False)
        if timer_active:
            systemctl("start", timer, check=False)
        raise


def main(operation, job, kind, hour, minute, script):
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    directory = config / "systemd/user"
    units = tuple(directory / f"{job}.{suffix}" for suffix in ("service", "timer"))
    if kind == "sync" and legacy_sync(units, script):
        if operation == "remove":
            raise ValueError(f"Keep a backup and remove the custom {job} units manually.")
        return
    current = tuple(existing(unit, kind) for unit in units)
    names = [unit.name for unit, content in zip(units, current) if content is None]
    if names:
        units_found = systemctl("list-unit-files", "--no-legend", "--no-pager", *names, capture=True, check=False)
        if units_found.returncode not in (0, 1) or units_found.stdout.strip() or units_found.stderr.strip():
            raise ValueError(f"Check the existing systemd unit for {job}.")
    if operation == "remove":
        remove(units, current)
        return

    command = " ".join(quoted(value) for value in (sys.executable, script))
    service = f"""[Service]
Type=oneshot
ExecStart=:{command}
WorkingDirectory=%h/.local/state/agent-memory/{kind}
UMask=0077
Environment={quoted("PATH=" + os.environ["PATH"])}
"""
    timing = "OnStartupSec=1s\nOnCalendar=*:0/5" if kind == "sync" else f"OnCalendar=*-*-* {int(hour):02d}:{int(minute):02d}:00"
    timer = f"""[Timer]
{timing}

[Install]
WantedBy=timers.target
"""
    install(units, current, (managed(kind, service), managed(kind, timer)))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
