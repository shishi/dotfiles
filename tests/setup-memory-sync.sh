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
label=local.agent-memory-sync-test
plist="$HOME/Library/LaunchAgents/$label.plist"
mkdir -p "$bin" "$state" "$(dirname "$config")" "$(dirname "$plist")" "$HOME/.agent-shared/bin"
touch "$state/personal.active" "$bin/memory-sqlite" "$bin/memory-collector" "$bin/install-memory-collector.sh" "$HOME/.agent-shared/bin/memory-sync"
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
if [ -f "$installer" ]; then cp "$installer" "$bin/"; fi
sed -n '/^setup_memory() ($/,/^)/p' "$root/setup.sh" > "$tmp/setup"
. "$tmp/setup"
cat > "$tmp/launchctl" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$HOME/log"
case "$1" in
  print) cat "$HOME/loaded" ;;
  bootout) rm "$HOME/loaded" ;;
  bootstrap) test -f "$3" && touch "$HOME/loaded" ;;
  *) exit 1 ;;
esac
SH
printf '#!/usr/bin/env bash\ntest -f "$2"\n' > "$tmp/plutil"
chmod +x "$tmp/launchctl" "$tmp/plutil"
os_name=Darwin
setup_memory
echo '{}' > "$config"
setup_memory
test ! -e "$HOME/log"
test ! -e "$state/sync"
echo '{"peer":"example","id":"client","job":"local.agent-memory-sync-test"}' > "$config"
os_name=Linux
setup_memory
test ! -e "$state/sync"
os_name=Darwin
python3 - "$plist" "$state" <<'PY'
from pathlib import Path
import plistlib, sys
path = Path(sys.argv[1])
path.write_bytes(plistlib.dumps(dict(Label=path.stem, StartInterval=300, RunAtLoad=True,
    ProgramArguments=[sys.executable, str(Path(sys.argv[2]) / "test-sync" / "run_sync.py")])))
PY
cp "$plist" "$tmp/old"
echo 'state = running' > "$HOME/loaded"
if (set -e; setup_memory); then exit 1; fi
cmp "$tmp/old" "$plist"
: > "$HOME/loaded"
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
}
function New-ScheduledTaskAction($Execute,$Argument,$WorkingDirectory) {
    if ($Argument -ne ([string][char]34 + (Join-Path $HOME '.agent-shared\bin\memory-sync') + [char]34)) { throw 'argument' }
    if ($WorkingDirectory -ne (Join-Path $HOME '.local\state\agent-memory\sync')) { throw 'work' }
    if ((Split-Path $Execute -Leaf) -ne 'pythonw.exe') { throw 'python' }
    return 'new'
}
function Set-ScheduledTask($TaskName,$TaskPath,$Action) {
    if ($TaskName -ne 'local.agent-memory-sync-test' -or $TaskPath -ne '\' -or $Action -ne 'new') { throw 'action' }
    New-Item -ItemType File -Path (Join-Path $env:SYNC_FIXTURE 'updated')
}
function Register-ScheduledTask { throw 'unexpected registration' }
PS
)
$4"
SH
  chmod +x "$tmp/powershell.exe"
  os_name=$(uname -s)
  setup_memory
  test -f "$HOME/updated"
  ;;
esac
