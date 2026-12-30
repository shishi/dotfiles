#!/usr/bin/env bash
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home & user" PATH="$tmp:$PATH"
export XDG_CONFIG_HOME="$tmp/config"
mkdir -p "$HOME/.agent-shared"
ln -s "$root/agent-shared/bin" "$HOME/.agent-shared/bin"
installer="$HOME/.agent-shared/bin/install-memory-collector.sh"

cat > "$tmp/systemctl" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$HOME/log"
[[ "$*" != *"${INACTIVE:-none}" || "$2" != is-active ]]
SH
chmod +x "$tmp/systemctl"
touch "$HOME/log"
if [[ $(uname -s) == Linux ]]; then
  dropin="$XDG_CONFIG_HOME/systemd/user/memory-collector.service.d/10-dotfiles-python.conf"
  mkdir -p "$(dirname "$dropin")"
  echo '[Service]' > "$(dirname "$dropin")/override.conf"
  ln -s "$(command -v python3)" "$tmp/python3"
  bash "$installer" Linux
  grep -Fxq "ExecStart=\"$tmp/python3\" %h/.agent-shared/bin/memory-collector watch" "$dropin"
  grep -Fxq -- "--user enable $HOME/.agent-shared/bin/memory-collector.service $HOME/.agent-shared/bin/memory-collector.timer" "$HOME/log"
  grep -Fxq -- '--user start memory-collector.timer' "$HOME/log"
  mkdir "$tmp/new %h"
  ln -s "$tmp/python3" "$tmp/new %h/python3"
  PATH="$tmp/new %h:$PATH" bash "$installer" Linux
  grep -Fxq "ExecStart=\"$tmp/new %%h/python3\" %h/.agent-shared/bin/memory-collector watch" "$dropin"
  test "$(grep -Fxc -- '--user restart memory-collector.service' "$HOME/log")" = 2
  grep -Fxq '[Service]' "$(dirname "$dropin")/override.conf"
  for unit in memory-collector.service memory-collector.timer; do
    if INACTIVE="$unit" bash "$installer" Linux; then exit 1; fi
  done
  sed 's|^ExecStart="[^"]*"|ExecStart="/custom/python3"|' "$dropin" > "$tmp/custom"
  cp "$tmp/custom" "$dropin"
  if bash "$installer" Linux 2>/dev/null; then exit 1; fi
  cmp "$tmp/custom" "$dropin"
fi

cat > "$tmp/launchctl" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$HOME/log"
case "$1" in
  print) test -f "$HOME/loaded" ;;
  bootstrap) test -f "$3" && touch "$HOME/loaded" ;;
  kickstart) test -f "$HOME/loaded" ;;
  *) exit 1 ;;
esac
SH
chmod +x "$tmp/launchctl"
label=local.agent-memory-collector
plist="$HOME/Library/LaunchAgents/$label.plist"
bash "$installer" Darwin
bash "$installer" Darwin
test "$(grep -Fxc "bootstrap gui/$UID $plist" "$HOME/log")" = 1
grep -Fxq "kickstart -k gui/$UID/$label" "$HOME/log"
python3 - "$plist" "$HOME/.agent-shared/bin/memory-collector" <<'PY'
from pathlib import Path
import plistlib
import sys

agent = plistlib.loads(Path(sys.argv[1]).read_bytes())
assert agent["Label"] == "local.agent-memory-collector"
assert agent["KeepAlive"] is True
python, collector, command = agent["ProgramArguments"]
assert python == sys.executable and Path(collector) == Path(sys.argv[2]) and command == "watch"
PY
echo custom > "$plist"
if bash "$installer" Darwin 2>/dev/null; then exit 1; fi
grep -Fxq custom "$plist"

cat > "$tmp/powershell.exe" <<'SH'
#!/usr/bin/env bash
echo "$*" >> "$HOME/log"
exit "${PS_STATUS:-0}"
SH
chmod +x "$tmp/powershell.exe"
bash "$installer" MINGW64_NT-10.0
grep -Fq 'New-ScheduledTaskTrigger -AtLogOn -User' "$HOME/log"
grep -Fq 'Stop-ScheduledTask' "$HOME/log"
grep -Fq 'Start-ScheduledTask' "$HOME/log"
if PS_STATUS=1 bash "$installer" MSYS_NT-10.0; then exit 1; fi
if bash "$installer" unknown; then exit 1; fi
