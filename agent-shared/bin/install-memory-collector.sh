#!/usr/bin/env bash
set -eu
collector="$HOME/.agent-shared/bin/memory-collector"
case "$1" in
Linux)
  dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/memory-collector.service.d"
  mkdir -p "$dir"
  python3 - "$dir/10-dotfiles-python.conf" <<'PY'
from hashlib import sha256
from pathlib import Path
import sys
import tempfile

def generated(body):
    return f"# dotfiles sha256={sha256(body.encode()).hexdigest()}\n{body}"

path = Path(sys.argv[1])
python = sys.executable.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
config = generated(f"""[Service]
Type=exec
ExecStart=
ExecStart="{python}" %h/.agent-shared/bin/memory-collector watch
""")
if path.is_symlink():
    sys.exit(f"{path} はシンボリックリンクです。既存の設定を確認してください。")
if path.exists():
    old = path.read_text()
    if old == config:
        sys.exit(0)
    if old != generated(old.partition("\n")[2]):
        sys.exit(f"{path} の設定が異なります。既存の起動設定を確認してください。")
with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as file:
    file.write(config)
Path(file.name).replace(path)
PY
  systemctl --user enable "$collector.service" "$collector.timer"
  systemctl --user restart memory-collector.service
  systemctl --user start memory-collector.timer
  systemctl --user is-active --quiet memory-collector.service
  systemctl --user is-active --quiet memory-collector.timer
  ;;
Darwin)
  label=local.agent-memory-collector
  plist="$HOME/Library/LaunchAgents/$label.plist"
  mkdir -p "$HOME/Library/LaunchAgents"
  python3 - "$label" "$plist" "$collector" <<'PY'
from pathlib import Path
import plistlib
import sys

_, label, filename, collector = sys.argv
path = Path(filename)
agent = dict(Label=label, ProgramArguments=[sys.executable, collector, "watch"], KeepAlive=True)
if path.exists():
    if plistlib.loads(path.read_bytes()) != agent:
        sys.exit(f"{path} の設定が異なります。既存の起動設定を確認してください。")
else:
    with path.open("xb") as file:
        plistlib.dump(agent, file)
PY
  if ! launchctl print "gui/$UID/$label" >/dev/null 2>&1; then
    launchctl bootstrap "gui/$UID" "$plist"
  fi
  launchctl kickstart -k "gui/$UID/$label"
  ;;
MINGW* | MSYS*)
  python=$(python3 -X utf8 -c 'import sys; print(sys.executable, end="")')
  COLLECTOR_PYTHON="$python" MSYS2_ARG_CONV_EXCL='*' powershell.exe -NoProfile -NonInteractive -Command "$(cat <<'PS'
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$name = 'AgentMemoryCollector-' + $identity.User.Value
$python = Join-Path (Split-Path $env:COLLECTOR_PYTHON) 'pythonw.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'pythonw.exe not found' }
$script = Join-Path $HOME '.agent-shared\bin\memory-collector'
$arguments = [string][char]34 + $script + [char]34 + ' watch'
$task = Get-ScheduledTask -TaskPath '\' | Where-Object TaskName -eq $name
if (!$task) {
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
    $action = New-ScheduledTaskAction -Execute $python -Argument $arguments
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive
    $task = Register-ScheduledTask -TaskName $name -Trigger $trigger -Action $action -Settings $settings -Principal $principal
} elseif ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $python -or
          $task.Actions[0].Arguments -ne $arguments -or $task.Triggers.Count -ne 1 -or
          !$task.Triggers[0].Enabled -or $task.Triggers[0].CimClass.CimClassName -ne 'MSFT_TaskLogonTrigger') {
    throw "Check the existing scheduled task $name"
}
if ($task.State -in 'Running', 'Queued') {
    Stop-ScheduledTask -InputObject $task
    for ($i = 0; $i -lt 50; $i++) {
        $task = Get-ScheduledTask -TaskPath '\' -TaskName $name
        if ($task.State -notin 'Running', 'Queued') { break }
        Start-Sleep -Milliseconds 200
    }
    if ($task.State -in 'Running', 'Queued') { throw "Could not stop $name" }
}
Start-ScheduledTask -InputObject $task
for ($i = 0; $i -lt 50; $i++) {
    Start-Sleep -Milliseconds 200
    $task = Get-ScheduledTask -TaskPath '\' -TaskName $name
    if ($task.State -eq 'Running') { break }
}
if ($task.State -ne 'Running') { throw "Could not start $name" }
PS
)"
  ;;
*) exit 1 ;;
esac
