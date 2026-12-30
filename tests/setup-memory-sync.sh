#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home & user" PATH="$tmp:$PATH"
export DOTDIR="$tmp/repo"
bin="$DOTDIR/agent-shared/bin"
state="$HOME/.local/state/agent-memory"
config="$HOME/.config/agent-memory/sync.json"
consolidate_config="$HOME/.config/agent-memory/consolidate.json"
export XDG_CONFIG_HOME="$HOME/xdg"
label=local.agent-memory-sync-test
plist="$HOME/Library/LaunchAgents/$label.plist"
mkdir -p "$bin" "$state" "$(dirname "$config")" "$(dirname "$plist")" "$HOME/.agent-shared/bin"
touch "$state/personal.active" "$bin/memory-sqlite" "$bin/memory-collector" "$bin/install-memory-collector.sh" \
  "$HOME/.agent-shared/bin/memory-sync" "$HOME/.agent-shared/bin/memory-consolidate"
cat > "$bin/memory-collector" <<'PYTHON'
from pathlib import Path
import sys
flag = Path(__file__).with_name("registered")
if sys.argv[1] == "enable":
    flag.unlink(missing_ok=True)
elif sys.argv[1] == "once":
    assert flag.is_file()
PYTHON
echo 'touch "$(dirname "$0")/registered"' > "$bin/install-memory-collector.sh"
installer="$root/agent-shared/bin/install-memory-sync.sh"
cp "$installer" "$root/agent-shared/bin/memory_job_systemd.py" "$bin/"
sed -n '/^setup_memory() ($/,/^)/p' "$root/setup.sh" > "$tmp/setup"
. "$tmp/setup"
cat > "$tmp/launchctl" <<'SH'
#!/usr/bin/env bash
set -eu
echo "$*" >> "$HOME/log"
case "$1" in
  print)
    case "$2" in
      gui/*/*) cat "$HOME/${2##*/}.loaded" ;;
      gui/*) ;;
      *) exit 1 ;;
    esac
    ;;
  print-disabled) ;;
  bootout) rm "$HOME/${2##*/}.loaded" ;;
  bootstrap)
    file=${3##*/}
    test -f "$3"
    touch "$HOME/${file%.plist}.loaded"
    ;;
  *) exit 1 ;;
esac
SH
printf '#!/usr/bin/env bash\ntest -f "$2"\n' > "$tmp/plutil"
chmod +x "$tmp/launchctl" "$tmp/plutil"
cat > "$tmp/systemctl" <<'SH'
#!/usr/bin/env bash
set -eu
test "$1" = --user
shift
printf '%s\n' "$*" >> "$HOME/systemctl.log"
case "$1" in
  list-unit-files) exit 1 ;;
  daemon-reload) ;;
  show)
    case "$3" in
      ActiveState) if grep -Fxq "$5" "$HOME/active-units" 2>/dev/null; then echo active; else echo inactive; fi ;;
      UnitFileState) echo enabled ;;
      *) exit 1 ;;
    esac
    ;;
  enable) test "$2" = --now; printf '%s\n' "$3" >> "$HOME/active-units" ;;
  disable) test "$2" = --now; sed "/^$3\$/d" "$HOME/active-units" > "$HOME/active-units.new"
    mv "$HOME/active-units.new" "$HOME/active-units" ;;
  *) exit 1 ;;
esac
SH
chmod +x "$tmp/systemctl"
os_name=Darwin
setup_memory
echo '{}' > "$config"
setup_memory
echo '{"peer":"example","id":"manual"}' > "$config"
setup_memory
echo '{"folder":"/example","id":"manual"}' > "$config"
setup_memory
test ! -e "$HOME/log"
test ! -e "$state/sync"
echo '{"peer":"example","id":"client","job":"local.agent-memory-sync-test"}' > "$config"
case "$(uname -s)" in
Linux | Darwin)
  os_name=Linux
  setup_memory
  units="$XDG_CONFIG_HOME/systemd/user"
  cp "$units/$label.service" "$tmp/service"
  cp "$units/$label.timer" "$tmp/timer"
  printf '[Service]\nType=oneshot\nExecStart=/usr/bin/python3 "%%h/.agent-shared/bin/memory-sync"\n' > "$units/$label.service"
  printf '[Timer]\nOnCalendar=*:0/7\n' > "$units/$label.timer"
  setup_memory
  grep -Fxq 'OnCalendar=*:0/7' "$units/$label.timer"
  cp "$tmp/service" "$units/$label.service"
  cp "$tmp/timer" "$units/$label.timer"
  if [ ! -f "$units/$label.timer" ]; then
    echo 'Linux setup did not schedule configured sync.' >&2
    exit 1
  fi
  grep -Fxq 'OnCalendar=*:0/5' "$units/$label.timer"
  grep -Fq '.agent-shared/bin/memory-sync"' "$units/$label.service"
  grep -Fxq 'WorkingDirectory=%h/.local/state/agent-memory/sync' "$units/$label.service"
  test ! -e "$units/agent-memory-consolidate.timer"
  printf '{"job":"agent-memory-consolidate","hour":4,"minute":25}\n' > "$consolidate_config"
  setup_memory
  grep -Fxq 'OnCalendar=*-*-* 04:25:00' "$units/agent-memory-consolidate.timer"
  grep -Fq '.agent-shared/bin/memory-consolidate"' "$units/agent-memory-consolidate.service"
  grep -Fxq 'agent-memory-consolidate.timer' "$HOME/active-units"
  echo '{"job":"renamed-memory-consolidate"}' > "$consolidate_config"
  if (set -e; setup_memory); then
    echo 'Changing the job name left two consolidation schedules.' >&2
    exit 1
  fi
  test ! -e "$units/renamed-memory-consolidate.timer"
  bash "$bin/install-memory-sync.sh" Linux consolidate remove
  test -f "$consolidate_config.disabled"
  test ! -e "$consolidate_config"
  test ! -e "$units/agent-memory-consolidate.timer"
  test ! -e "$units/agent-memory-consolidate.service"
  setup_memory
  grep -Fxq "$label.timer" "$HOME/active-units"
  if grep -Fxq 'agent-memory-consolidate.timer' "$HOME/active-units"; then exit 1; fi
  ;;
esac
os_name=Darwin
python3 - "$plist" "$state" <<'PY'
from pathlib import Path
import plistlib, sys
path = Path(sys.argv[1])
path.write_bytes(plistlib.dumps(dict(Label=path.stem, StartInterval=300, RunAtLoad=True,
    ProgramArguments=[sys.executable, str(Path(sys.argv[2]) / "test-sync" / "run_sync.py")])))
PY
cp "$plist" "$tmp/old"
echo 'state = running' > "$HOME/$label.loaded"
if (set -e; setup_memory); then exit 1; fi
cmp "$tmp/old" "$plist"
: > "$HOME/$label.loaded"
setup_memory
setup_memory
python3 - "$plist" "$HOME" <<'PY'
from pathlib import Path
import plistlib, sys
path, home = map(Path, sys.argv[1:])
agent = plistlib.loads(path.read_bytes())
assert agent["ProgramArguments"] == [sys.executable, str(home / ".agent-shared/bin/memory-sync")], agent
assert agent["WorkingDirectory"] == str(home / ".local/state/agent-memory/sync")
assert agent["StartInterval"] == 300 and agent["RunAtLoad"] and agent["Label"] == path.stem
PY
test "$(grep -c '^bootstrap ' "$HOME/log")" = 1
test "$(grep -c '^bootout ' "$HOME/log")" = 1

consolidate_plist="$HOME/Library/LaunchAgents/agent-memory-consolidate.plist"
echo '{"job":"agent-memory-consolidate"}' > "$consolidate_config"
setup_memory
python3 - "$consolidate_plist" "$HOME" <<'PY'
from pathlib import Path
import plistlib, sys
path, home = map(Path, sys.argv[1:])
agent = plistlib.loads(path.read_bytes())
assert agent["ProgramArguments"] == [sys.executable, str(home / ".agent-shared/bin/memory-consolidate")]
assert agent["StartCalendarInterval"] == {"Hour": 3, "Minute": 0}
assert "RunAtLoad" not in agent
PY
echo '{"job":"agent-memory-consolidate","hour":5,"minute":12}' > "$consolidate_config"
setup_memory
python3 - "$consolidate_plist" <<'PY'
from pathlib import Path
import plistlib, sys
agent = plistlib.loads(Path(sys.argv[1]).read_bytes())
assert agent["StartCalendarInterval"] == {"Hour": 5, "Minute": 12}
PY
bash "$bin/install-memory-sync.sh" Darwin consolidate remove
test ! -e "$consolidate_config"
test ! -e "$HOME/agent-memory-consolidate.loaded"
test ! -e "$consolidate_plist"
test -f "$HOME/$label.loaded"
setup_memory
test ! -e "$consolidate_plist"

bash "$bin/install-memory-sync.sh" Darwin sync remove
test -f "$config.disabled"
python3 - "$config" <<'PYTHON'
import json, sys
from pathlib import Path
assert json.loads(Path(sys.argv[1]).read_bytes()) == {"id": "client", "peer": "example"}
PYTHON
setup_memory
test ! -e "$plist"
cp "$config.disabled" "$config"
setup_memory
test -f "$plist"
test -f "$HOME/$label.loaded"

python3 - "$plist" <<'PY'
from pathlib import Path
import plistlib, sys
path = Path(sys.argv[1])
agent = plistlib.loads(path.read_bytes())
agent["ProgramArguments"] = [sys.executable, "/other/task"]
path.write_bytes(plistlib.dumps(agent))
PY
cp "$plist" "$tmp/other"
if bash "$bin/install-memory-sync.sh" Darwin 2>/dev/null; then exit 1; fi
cmp "$tmp/other" "$plist"

case "$(uname -s)" in
MINGW* | MSYS*)
  export SYNC_PS=$(command -v powershell.exe)
  export SYNC_FIXTURE=$(cygpath -w "$HOME")
  cat > "$tmp/powershell.exe" <<'SH'
#!/usr/bin/env bash
exec "$SYNC_PS" -NoProfile -NonInteractive -Command "$(cat <<'PS'
$ErrorActionPreference = 'Stop'
function Get-ScheduledTask($TaskPath) {
    $entry = Join-Path $HOME '.local\state\agent-memory\test-sync\run_sync.py'
    $old = @{Execute='C:\Python\pythonw.exe'; Arguments=([string][char]34 + $entry + [char]34)}
    [pscustomobject]@{TaskName='local.agent-memory-sync-test'; Actions=@($old); State='Disabled'}
    $record = Join-Path $env:SYNC_FIXTURE 'registered-daily'
    if (Test-Path -LiteralPath $record) {
        $entry = Join-Path $HOME '.agent-shared\bin\memory-consolidate'
        $work = Join-Path $HOME '.local\state\agent-memory\consolidate'
        $action = @{Execute=(Join-Path (Split-Path $env:MEMORY_JOB_PYTHON) 'pythonw.exe'); Arguments=([string][char]34 + $entry + [char]34); WorkingDirectory=$work}
        $trigger = @{CimClass=@{CimClassName='MSFT_TaskDailyTrigger'}; DaysInterval=1; StartBoundary=(Get-Content -LiteralPath $record); Enabled=$true}
        [pscustomobject]@{TaskName='agent-memory-consolidate'; Actions=@($action); Triggers=@($trigger); State='Ready'}
    }
}
function New-ScheduledTaskAction($Execute,$Argument,$WorkingDirectory) {
    if ($Argument -ne ([string][char]34 + (Join-Path $HOME ".agent-shared\bin\memory-$($env:MEMORY_JOB_KIND)") + [char]34)) { throw 'argument' }
    if ($WorkingDirectory -ne (Join-Path $HOME ".local\state\agent-memory\$($env:MEMORY_JOB_KIND)")) { throw 'work' }
    if ((Split-Path $Execute -Leaf) -ne 'pythonw.exe') { throw 'python' }
    return 'new'
}
function Set-ScheduledTask($TaskName,$TaskPath,$Action) {
    if ($TaskName -ne 'local.agent-memory-sync-test' -or $TaskPath -ne '\' -or $Action -ne 'new') { throw 'action' }
    New-Item -ItemType File -Path (Join-Path $env:SYNC_FIXTURE 'updated')
}
function New-ScheduledTaskTrigger([switch]$Daily,$At) {
    if (!$Daily -or $At.Hour -ne 6 -or $At.Minute -ne 42) { throw 'daily time' }
    @{StartBoundary=$At.ToString('s')}
}
function New-ScheduledTaskPrincipal($UserId,$LogonType,$RunLevel) {
    if (!$UserId -or $LogonType -ne 'Interactive' -or $RunLevel -ne 'Limited') { throw 'principal' }
    'local'
}
function New-ScheduledTaskSettingsSet($MultipleInstances,[switch]$AllowStartIfOnBatteries,[switch]$DontStopIfGoingOnBatteries) {
    if ($MultipleInstances -ne 'IgnoreNew') { throw 'multiple instances' }
    'settings'
}
function Register-ScheduledTask($TaskName,$Action,$Trigger,$Settings,$Principal) {
    if ($TaskName -ne 'agent-memory-consolidate' -or $Action -ne 'new' -or
        $Trigger.Count -ne 1 -or $Principal -ne 'local' -or $Settings -ne 'settings') { throw 'registration' }
    Set-Content -LiteralPath (Join-Path $env:SYNC_FIXTURE 'registered-daily') -Value $Trigger[0].StartBoundary
}
function Unregister-ScheduledTask($InputObject,[switch]$Confirm) {
    if ($Confirm -or $InputObject.TaskName -ne 'agent-memory-consolidate') { throw 'removal' }
    Remove-Item -LiteralPath (Join-Path $env:SYNC_FIXTURE 'registered-daily')
}
PS
)
$4"
SH
  chmod +x "$tmp/powershell.exe"
  os_name=$(uname -s)
  setup_memory
  test -f "$HOME/updated"
  echo '{"job":"agent-memory-consolidate","hour":6,"minute":42}' > "$consolidate_config"
  bash "$bin/install-memory-sync.sh" "$os_name" consolidate
  test -f "$HOME/registered-daily"
  bash "$bin/install-memory-sync.sh" "$os_name" consolidate
  bash "$bin/install-memory-sync.sh" "$os_name" consolidate remove
  test ! -e "$HOME/registered-daily"
  test ! -e "$consolidate_config"
  test -f "$config"
  ;;
esac
