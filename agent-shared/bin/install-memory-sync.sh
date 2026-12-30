#!/usr/bin/env bash
set -eu
umask 077
os_name=$1
kind=${2:-sync}
operation=${3:-install}
case "$kind" in sync | consolidate) ;; *) exit 2 ;; esac
case "$operation" in install | remove) ;; *) exit 2 ;; esac
config="$HOME/.config/agent-memory/$kind.json"
if [ ! -f "$config" ]; then exit 0; fi
schedule=$(python3 - "$config" "$kind" <<'PY'
import json
from pathlib import Path
import re
import sys

path, kind = Path(sys.argv[1]), sys.argv[2]
settings = json.loads(path.read_bytes())
if not isinstance(settings, dict):
    sys.exit(f"Invalid {path.name}")
keys = {"job", "id", "peer", "folder"} if kind == "sync" else {"job", "hour", "minute"}
if not keys.intersection(settings) or (kind == "sync" and "job" not in settings):
    sys.exit(0)


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value)


job = settings.get("job")
hour, minute = settings.get("hour", 3), settings.get("minute", 0)
valid = matches(job, r"[A-Za-z0-9][A-Za-z0-9_.-]*")
if kind == "sync":
    client = settings.get("id")
    valid = valid and matches(client, r"[A-Za-z0-9_-]+") and client != "server"
    if "folder" in settings:
        folder = settings["folder"]
        valid = (valid and "peer" not in settings and isinstance(folder, str)
                 and "\0" not in folder and Path(folder).is_absolute())
    else:
        valid = valid and matches(settings.get("peer"), r"[A-Za-z0-9_][A-Za-z0-9_.@-]*")
    hour, minute = 0, 0
valid = valid and type(hour) is int and 0 <= hour <= 23 and type(minute) is int and 0 <= minute <= 59
if not valid:
    sys.exit(f"Invalid {path.name}")
print(job, hour, minute)
PY
)
if [ -z "$schedule" ]; then exit 0; fi
read -r job hour minute <<< "$schedule"
work="$HOME/.local/state/agent-memory/$kind"
script="$HOME/.agent-shared/bin/memory-$kind"
job_record="$work/scheduled-job"
test ! -L "$work"
test ! -L "$job_record"
registered=
if [ -e "$job_record" ]; then
  test -f "$job_record"
  registered=$(cat "$job_record")
  if [[ ! $registered =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]]; then
    echo "Check the saved schedule name for memory-$kind." >&2
    exit 1
  fi
  if [ "$operation" = remove ]; then
    job=$registered
  elif [ "$registered" != "$job" ]; then
    echo "Remove $registered before changing the schedule name to $job." >&2
    exit 1
  fi
fi
if [ "$operation" = install ]; then
  test -f "$script"
  mkdir -p "$work"
  chmod 700 "$work"
fi

install_launch_agent() (
  dir="$HOME/Library/LaunchAgents"
  domain="gui/$UID"
  plist="$dir/$job.plist"
  target="$domain/$job"
  if [ "$operation" = remove ] && [ ! -e "$plist" ] && [ ! -L "$plist" ]; then
    launchctl print "$domain" >/dev/null
    if launchctl print "$target" >/dev/null 2>&1; then
      echo "Check the existing LaunchAgent $job" >&2
      exit 1
    fi
    exit 0
  fi
  mkdir -p "$dir"
  tmp=$(mktemp -d "$dir/.$kind.XXXXXX")
  trap 'rm -f "$tmp/new" "$tmp/old"; rmdir "$tmp"' EXIT
  python3 - "$plist" "$tmp/new" "$work" "$script" "$kind" "$hour" "$minute" <<'PY'
from pathlib import Path
import os
import plistlib
import sys

path, new, work, script = map(Path, sys.argv[1:5])
kind, hour, minute = sys.argv[5:]
if path.is_symlink():
    sys.exit(f"Unexpected symlink: {path}")
agent = dict(Label=path.stem, ProgramArguments=[sys.executable, str(script)],
             ProcessType="Background", Umask=0o077, EnvironmentVariables={"PATH": os.environ["PATH"]})
if kind == "sync":
    agent.update(RunAtLoad=True, StartInterval=300)
if path.exists():
    agent = plistlib.loads(path.read_bytes())
    python, entry = agent["ProgramArguments"]
    old = Path(entry)
    legacy = (kind == "sync" and old.parent.parent == work.parent
              and old.parent.name.endswith("-sync") and old.name == "run_sync.py")
    if agent["Label"] != path.stem or "Program" in agent or (old != script and not legacy):
        sys.exit(f"Unrelated LaunchAgent: {path}")
    agent["ProgramArguments"] = [python, str(script)]
if kind == "consolidate":
    agent["StartCalendarInterval"] = dict(Hour=int(hour), Minute=int(minute))
agent["WorkingDirectory"] = str(work)
new.write_bytes(plistlib.dumps(agent))
PY
  loaded=false
  if current=$(launchctl print "$target" 2>/dev/null); then loaded=true; fi
  if [ "$operation" = remove ]; then
    launchctl print "$domain" >/dev/null
    if $loaded; then
      if grep -Eq '^[[:space:]]*(pid =|state = running)' <<< "$current"; then
        echo "Wait for $job to finish." >&2
        exit 1
      fi
      launchctl bootout "$target"
    fi
    rm "$plist"
    exit 0
  fi
  plutil -lint "$tmp/new"
  disabled=false
  if launchctl print-disabled "$domain" 2>/dev/null |
    grep -Fq -e "\"$job\" => disabled" -e "\"$job\" => true"; then disabled=true; fi
  if cmp -s "$tmp/new" "$plist"; then
    if ! $loaded && ! $disabled; then launchctl bootstrap "$domain" "$plist"; fi
    exit 0
  fi
  if [ -f "$plist" ]; then cp "$plist" "$tmp/old"; fi
  if $loaded; then
    test -f "$tmp/old"
    if grep -Eq '^[[:space:]]*(pid =|state = running)' <<< "$current"; then
      echo "Wait for $job to finish." >&2
      exit 1
    fi
    launchctl bootout "$target"
  fi
  if ! mv "$tmp/new" "$plist" || { ! $disabled && ! launchctl bootstrap "$domain" "$plist"; }; then
    if [ -f "$tmp/old" ]; then
      mv "$tmp/old" "$plist"
      if $loaded; then launchctl bootstrap "$domain" "$plist"; fi
    else
      rm -f "$plist"
    fi
    exit 1
  fi
)

case "$os_name" in
Linux)
  python3 "$(dirname "$0")/memory_job_systemd.py" "$operation" "$job" "$kind" "$hour" "$minute" "$script"
  ;;
Darwin)
  install_launch_agent
  ;;
MINGW* | MSYS*)
  python=$(python3 -X utf8 -c 'import sys; print(sys.executable, end="")')
  MEMORY_JOB="$job" MEMORY_JOB_PYTHON="$python" MEMORY_JOB_KIND="$kind" MEMORY_JOB_OPERATION="$operation" \
    MEMORY_JOB_HOUR="$hour" MEMORY_JOB_MINUTE="$minute" MSYS2_ARG_CONV_EXCL='*' \
    powershell.exe -NoProfile -NonInteractive -Command "$(cat <<'PS'
$ErrorActionPreference = 'Stop'
$name = $env:MEMORY_JOB
$kind = $env:MEMORY_JOB_KIND
$state = Join-Path $HOME '.local\state\agent-memory'
$work = Join-Path $state $kind
$script = Join-Path $HOME ".agent-shared\bin\memory-$kind"
$arguments = [string][char]34 + $script + [char]34
$task = Get-ScheduledTask -TaskPath '\' | Where-Object TaskName -eq $name
if ($task) {
    $old = $task.Actions[0]
    $legacy = '^"' + [regex]::Escape($state) + '\\[^\\"]+-sync\\run_sync\.py"$'
    if ($task.Actions.Count -ne 1 -or (Split-Path $old.Execute -Leaf) -ne 'pythonw.exe' -or
        ($old.Arguments -ne $arguments -and ($kind -ne 'sync' -or $old.Arguments -notmatch $legacy))) {
        throw "Unrelated scheduled task: $name"
    }
}
if ($env:MEMORY_JOB_OPERATION -eq 'remove') {
    if ($task) {
        if ($task.State -in 'Running','Queued') { throw "Wait for $name to finish." }
        Unregister-ScheduledTask -InputObject $task -Confirm:$false
    }
    return
}
$python = Join-Path (Split-Path $env:MEMORY_JOB_PYTHON) 'pythonw.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'pythonw.exe not found' }
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $work
if ($kind -eq 'consolidate') {
    $at = (Get-Date).Date.AddHours([int]$env:MEMORY_JOB_HOUR).AddMinutes([int]$env:MEMORY_JOB_MINUTE)
    $daily = New-ScheduledTaskTrigger -Daily -At $at
}
if ($task) {
    $changes = @{}
    if ($old.Arguments -ne $arguments -or $old.Execute -ne $python -or $old.WorkingDirectory -ne $work) {
        $changes.Action = $action
    }
    if ($kind -eq 'consolidate') {
        $existing = $task.Triggers | Select-Object -First 1
        if ($task.Triggers.Count -ne 1 -or $existing.CimClass.CimClassName -ne 'MSFT_TaskDailyTrigger' -or
            $existing.DaysInterval -ne 1 -or ([datetime]$existing.StartBoundary).TimeOfDay -ne $at.TimeOfDay) {
            if ($null -ne $existing -and !$existing.Enabled) { $daily.Enabled = $false }
            $changes.Trigger = $daily
        }
    }
    if ($changes.Count -gt 0) {
        if ($task.State -in 'Running','Queued') { throw "Wait for $name to finish." }
        Set-ScheduledTask -TaskName $name -TaskPath '\' @changes | Out-Null
    }
} else {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    if ($kind -eq 'sync') {
        $login = New-ScheduledTaskTrigger -AtLogOn -User $user
        $timer = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5)
        $triggers = @($login, $timer)
    } else {
        $triggers = @($daily)
    }
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Principal $principal | Out-Null
}
PS
)"
  ;;
*) exit 1 ;;
esac

if [ "$operation" = remove ]; then
  backup="$config.disabled"
  number=0
  while [ -e "$backup" ] || [ -L "$backup" ]; do
    number=$((number + 1))
    backup="$config.disabled.$number"
  done
  mv "$config" "$backup"
  if [ "$kind" = sync ]; then
    python3 - "$backup" "$config" <<'PY'
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

backup, config = map(Path, sys.argv[1:])
settings = json.loads(backup.read_bytes())
settings.pop("job")
with NamedTemporaryFile(dir=config.parent, delete=False) as file:
    file.write(json.dumps(settings).encode())
Path(file.name).replace(config)
PY
  fi
  rm -f "$job_record"
elif [ -z "$registered" ]; then
  record_tmp=$(mktemp "$work/.scheduled-job.XXXXXX")
  trap 'rm -f "$record_tmp"' EXIT
  printf '%s\n' "$job" > "$record_tmp"
  mv "$record_tmp" "$job_record"
fi
