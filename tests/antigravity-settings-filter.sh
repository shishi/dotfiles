#!/usr/bin/env bash
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd -P)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME="$tmp/home" XDG_STATE_HOME="$tmp/state" XDG_CONFIG_HOME="$tmp/config" XDG_CACHE_HOME="$tmp/cache"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null
case "$(uname -s)" in MINGW*|MSYS*) export MSYS=winsymlinks:nativestrict USERPROFILE="$(cygpath -w "$HOME")" ;; esac
mkdir -p "$HOME/.gemini/antigravity-cli" "$tmp/repo/antigravity"
cd "$tmp/repo"
git init -q
cp "$repo/.gitattributes" .
for action in clean smudge; do
  git config "filter.antigravity-settings.$action" "bash '$repo/agent-shared/bin/$action-antigravity-settings.sh'"
done
git config filter.antigravity-settings.required true
file=antigravity/settings.json
cat > "$tmp/expected" <<'JSON'
{
  "agentMode": "auto",
  "toolPermission": "always-proceed",
  "enableTerminalSandbox": false,
  "historySize": 0,
  "permissions": {
    "allow": ["command(git status)"]
  }
}
JSON
live="$HOME/.gemini/antigravity-cli/settings.json"
for size in -2 true 0.5 '"0"'; do
  if jq --argjson size "$size" '.historySize = $size' "$tmp/expected" |
      bash "$repo/agent-shared/bin/clean-antigravity-settings.sh" >/dev/null 2>&1; then
    exit 1
  fi
done
for modes in '{"agentMode":null,"toolPermission":"future"}' '{"agentMode":"future","toolPermission":null}'; do
  jq --argjson modes "$modes" '. + $modes + {model:"local",historySize:2000,permissions:{allow:null,deny:null}}' "$tmp/expected" > "$live"
  cp "$tmp/expected" "$file"
  python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
  jq -es '(.[0] | del(.model)) == .[1] and .[0].model == "local"' "$file" "$tmp/expected" >/dev/null
done
jq '.agentMode = null | .toolPermission = null | .permissions.allow = null | .permissions.deny = null' "$tmp/expected" >"$tmp/nulls"
bash "$repo/agent-shared/bin/clean-antigravity-settings.sh" <"$tmp/nulls" | jq -es --slurpfile expected "$tmp/nulls" '.[0] == $expected[0]' >/dev/null
memory=$(python3 -c 'from pathlib import Path; print(Path("memory").resolve().as_posix())')
jq --arg dir "$memory" '.permissions.allow += ["write_file(" + $dir + ")"]' "$tmp/expected" > "$live"
python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
jq -e '.memoryRule == null' "$XDG_STATE_HOME/antigravity-settings/local.json" >/dev/null
mv "$live" "$tmp/user-settings"
ln -s "$PWD/$file" "$live"
python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
jq -e --arg dir "$memory" '.permissions.allow | index("write_file(" + $dir + ")") != null' "$file" >/dev/null
rm "$live"
jq '. + {model:"example"} | .permissions.deny = ["command(local)"]' "$tmp/expected" > "$live"
cp "$live" "$tmp/preinstall"
cp "$tmp/expected" "$file"
python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
mv "$live" "$live.back"
ln -s "$PWD/$file" "$live"
cmp "$live.back" "$tmp/preinstall"
jq -e '.model == "example" and (.permissions.deny | index("command(local)") != null)' "$live" >/dev/null
jq --arg dir "$tmp/local project" '. + {trustedWorkspaces: [$dir], model: "example", onboardingComplete: true, futureSetting: {account: "local"}} |
    .permissions.allow = ["write_file(" + $dir + ")", .permissions.allow[], "mcp(local/example)"] |
    .permissions.deny += ["read_file(C:\\local)"] | .permissions.ask = ["command(custom)"]' "$tmp/expected" > "$file"
cp "$file" "$tmp/original"
git add "$file"
git show ":$file" > "$tmp/public"
jq -e -s '.[0] == .[1]' "$tmp/expected" "$tmp/public" >/dev/null
cmp "$tmp/original" "$file"
jq '.agentMode = "unknown" | .permissions.allow = null' "$tmp/original" >"$file"
python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
jq -es '.[0].agentMode == .[1].agentMode and .[0].permissions.allow == .[1].permissions.allow and .[0].model == "example"' "$file" "$tmp/public" >/dev/null
cp "$tmp/original" "$file"
git add "$file"
if command -v agy >/dev/null; then
  (cd "$HOME" && agy --settings "$repo/antigravity/settings.json" plugin list --json >/dev/null)
else
  echo "manual: agy 自体の動作は、導入済みの端末でだけ確かめる"
fi

# 別の checkout の読み書きに、稼働中の設定を持ち出さない。
mkdir -p "$tmp/other/antigravity"
(cd "$tmp/other" && bash "$repo/agent-shared/bin/clean-antigravity-settings.sh" < "$tmp/public" >/dev/null &&
  bash "$repo/agent-shared/bin/smudge-antigravity-settings.sh" < "$tmp/public" > "$tmp/other-view")
jq -es '.[0] == .[1]' "$tmp/expected" "$tmp/other-view" >/dev/null

check_migration() (
  export XDG_STATE_HOME="$tmp/migration-state-$1"
  export HOME="$tmp/migration-home-$1"
  live="$HOME/.gemini/antigravity-cli/settings.json"
  state="$XDG_STATE_HOME/antigravity-settings/local.json"
  mkdir -p "${live%/*}" "${state%/*}" "$tmp/first/antigravity"
  cd "$tmp/first"
  grant="write_file($memory)"
  previous=$(python3 -c 'from pathlib import Path; print(Path("antigravity/settings.json").resolve().as_posix())')
  jq --arg grant "$grant" '.permissions.allow += [$grant, "command(local)"]' "$tmp/expected" > "$file"
  ln -s "$PWD/$file" "$live"
  jq -n --arg path "$previous" --arg rule "$grant" --slurpfile settings "$file" \
    '{managedPaths:{($path):$rule},memoryRule:$rule,settings:$settings[0]}' >"$state"
  if [ "$1" = interrupted ]; then
    cd "$tmp/other"
    cp "$tmp/expected" "$file"
    python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
    jq -e --arg grant "$grant" '.permissions.allow | index($grant) != null' "$live" >/dev/null
    python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
    rm "$live"
    ln -s "$PWD/$file" "$live"
  fi
  python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
  jq -e '.permissions.allow == ["command(git status)", "command(local)"]' "$live" >/dev/null
  jq -e 'has("memoryRule") == false and has("managedPaths") == false' "$state" >/dev/null
)
check_migration uninterrupted
check_migration interrupted

rm "$file"
git checkout-index -- "$file"
jq -es '.[0] == .[1]' "$tmp/original" "$file" >/dev/null
bash "$repo/agent-shared/bin/smudge-antigravity-settings.sh" < "$file" > "$tmp/repeated"
jq -es '.[0] == .[1]' "$tmp/original" "$tmp/repeated" >/dev/null
# Git 側の変更を復元時に上書きしない。
jq '.agentMode = "plan" | .toolPermission = "strict" | .permissions.allow = []' "$tmp/public" |
  bash "$repo/agent-shared/bin/smudge-antigravity-settings.sh" > "$tmp/new-view"
jq -e '.agentMode == "plan" and .toolPermission == "strict" and (.permissions.allow | length == 2 and index("command(git status)") == null)' "$tmp/new-view" >/dev/null
jq 'del(.toolPermission, .historySize)' "$tmp/public" | bash "$repo/agent-shared/bin/smudge-antigravity-settings.sh" |
  jq -e '(has("toolPermission") or has("historySize")) | not' >/dev/null
printf '{broken' > "$file"
if git add "$file" 2>/dev/null; then exit 1; fi
rm "$file"
git checkout-index -- "$file"
jq -es '.[0] == .[1]' "$tmp/original" "$file" >/dev/null
cp "$tmp/public" "$file"
git add "$file"
rm "$file"
git checkout-index -- "$file"
jq -es '.[0] == .[1]' "$tmp/public" "$file" >/dev/null
for mode in 'del(.agentMode)' '.agentMode = ""'; do
  jq "$mode" "$tmp/expected" > "$tmp/mode"
  jq '.permissions.deny += ["command(local)"]' "$tmp/mode" > "$file"
  cp "$file" "$tmp/live-mode"
  git add "$file"
  git show ":$file" | jq -es --slurpfile expected "$tmp/mode" '.[0] == $expected[0]' >/dev/null
  rm "$file"
  git checkout-index -- "$file"
  jq -es '.[0] == .[1]' "$tmp/live-mode" "$file" >/dev/null
done
# PowerShell / cmd はコマンド全体を照合する。
mkdir "$tmp/bin"
printf '#!/usr/bin/env bash\nexit 1\n' >"$tmp/bin/python3"
export REAL_PYTHON="$(command -v python3)"
printf '#!/usr/bin/env bash\nexec "$REAL_PYTHON" "$@"\n' >"$tmp/bin/python"
chmod +x "$tmp/bin/"*
for mode in clean smudge; do
  (cd "$tmp/other" && PATH="$tmp/bin:$PATH" bash "$repo/agent-shared/bin/$mode-antigravity-settings.sh" <"$tmp/expected") |
    jq -es --slurpfile expected "$tmp/expected" '.[0] == $expected[0]' >/dev/null
done
mkdir -p "$HOME/.agent-shared"
ln -s "$repo/agent-shared/hooks" "$HOME/.agent-shared/hooks"
printf '{}' | PATH="$tmp/bin:$PATH" bash "$repo/antigravity/hooks/antigravity-hook.sh" outward-readback-emit |
  jq -es '. == [{}]' >/dev/null
# 共通設定から外した sudo の拒否を旧端末の稼働設定から取り除き、端末固有の拒否は残す。
rm -f "$live"
jq '.permissions.deny = ["command(sudo)", "command(local)", "command(regex:(?i)^sudo(\\.exe)?(\\s+.*)?$)"]' "$tmp/expected" > "$live"
cp "$tmp/expected" "$file"
python3 "$repo/agent-shared/bin/antigravity-settings-filter.py" install
jq -e '.permissions.deny == ["command(local)"]' "$file" >/dev/null
jq -e '.agentMode == "auto" and .toolPermission == "always-proceed" and .enableTerminalSandbox == false and .historySize == 0 and
    ([.permissions.deny[]? | select(test("sudo"; "i"))] | length == 0)' "$repo/antigravity/settings.json" >/dev/null
echo 'PASS: public Git blob, local round trip, isolated checkout, updated policy and invalid input'
