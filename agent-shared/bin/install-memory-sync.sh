#!/usr/bin/env bash
set -eu
umask 077
config="$HOME/.config/agent-memory/sync.json"
if [ ! -f "$config" ] || [ "$1" = Linux ]; then exit 0; fi
job=$(jq -ej '
  if (has("job") or has("peer") or has("id")) | not then ""
  elif ([.id,.peer,.job] | all(type == "string" and length > 0)) and
       (.job | test("^[A-Za-z0-9][A-Za-z0-9_.-]*\\z"))
  then .job else error("Invalid sync.json") end' "$config")
if [ -z "$job" ]; then exit 0; fi
work="$HOME/.local/state/agent-memory/sync"
script="$HOME/.agent-shared/bin/memory-sync"
test -f "$script"
test ! -L "$work"
mkdir -p "$work"
chmod 700 "$work"
case "$1" in
Darwin)
  dir="$HOME/Library/LaunchAgents"
  mkdir -p "$dir"
  plist="$dir/$job.plist"
  target="gui/$UID/$job"
  tmp=$(mktemp -d "$dir/.sync.XXXXXX")
  trap 'rm -f "$tmp/new" "$tmp/old"; rmdir "$tmp"' EXIT
  python3 - "$plist" "$tmp/new" "$work" "$script" <<'PY'
from pathlib import Path
import os
import plistlib
import sys

path, new, work, script = map(Path, sys.argv[1:])
if path.is_symlink():
    sys.exit(f"Unexpected symlink: {path}")
agent = dict(Label=path.stem, ProgramArguments=[sys.executable, str(script)],
             RunAtLoad=True, StartInterval=300, ProcessType="Background", Umask=0o077,
             EnvironmentVariables={"PATH": os.environ["PATH"]})
if path.exists():
    agent = plistlib.loads(path.read_bytes())
    python, entry = agent["ProgramArguments"]
    old = Path(entry)
    if (agent["Label"] != path.stem or "Program" in agent or
            old != script and not (old.parent.parent == work.parent and
                                   old.parent.name.endswith("-sync") and old.name == "run_sync.py")):
        sys.exit(f"Unrelated LaunchAgent: {path}")
    agent["ProgramArguments"] = [python, str(script)]
agent["WorkingDirectory"] = str(work)
new.write_bytes(plistlib.dumps(agent))
PY
  plutil -lint "$tmp/new"
  loaded=false
  if current=$(launchctl print "$target" 2>/dev/null); then loaded=true; fi
  if cmp -s "$tmp/new" "$plist"; then
    if ! $loaded; then launchctl bootstrap "gui/$UID" "$plist"; fi
    exit 0
  fi
  if [ -f "$plist" ]; then cp "$plist" "$tmp/old"; fi
  if $loaded; then
    test -f "$tmp/old"
    if grep -Eq '^[[:space:]]*(pid =|state = running)' <<< "$current"; then exit 1; fi
    launchctl bootout "$target"
  fi
  if ! mv "$tmp/new" "$plist" || ! launchctl bootstrap "gui/$UID" "$plist"; then
    if [ -f "$tmp/old" ]; then
      mv "$tmp/old" "$plist"
      if $loaded; then launchctl bootstrap "gui/$UID" "$plist"; fi
    else
      rm -f "$plist"
    fi
    exit 1
  fi
  ;;
MINGW* | MSYS*)
  python=$(python3 -X utf8 -c 'import sys; print(sys.executable, end="")')
  SYNC_PYTHON="$python" SYNC_JOB="$job" MSYS2_ARG_CONV_EXCL='*' powershell.exe -NoProfile -NonInteractive -Command "$(cat <<'PS'
$ErrorActionPreference = 'Stop'
$name = $env:SYNC_JOB
$python = Join-Path (Split-Path $env:SYNC_PYTHON) 'pythonw.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'pythonw.exe not found' }
$state = Join-Path $HOME '.local\state\agent-memory'
$work = Join-Path $state 'sync'
$script = Join-Path $HOME '.agent-shared\bin\memory-sync'
$arguments = [string][char]34 + $script + [char]34
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $work
$task = Get-ScheduledTask -TaskPath '\' | Where-Object TaskName -eq $name
if ($task) {
    $old = $task.Actions[0]
    $legacy = '^"' + [regex]::Escape($state) + '\\[^\\"]+-sync\\run_sync\.py"$'
    if ($task.Actions.Count -ne 1 -or (Split-Path $old.Execute -Leaf) -ne 'pythonw.exe' -or
        ($old.Arguments -ne $arguments -and $old.Arguments -notmatch $legacy)) {
        throw "Unrelated scheduled task: $name"
    }
    if ($old.Arguments -eq $arguments -and $old.Execute -eq $python -and $old.WorkingDirectory -eq $work) { exit 0 }
    if ($task.State -in 'Running','Queued') { throw "Task is busy: $name" }
    Set-ScheduledTask -TaskName $name -TaskPath '\' -Action $action | Out-Null
} else {
    $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    $login = New-ScheduledTaskTrigger -AtLogOn -User $user
    $timer = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) -RepetitionInterval (New-TimeSpan -Minutes 5)
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $login,$timer -Settings $settings -Principal $principal | Out-Null
}
PS
)"
  ;;
*) exit 1 ;;
esac
