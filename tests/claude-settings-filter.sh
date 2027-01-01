#!/usr/bin/env bash
set -eu
# Claude の settings filter: model の指定は端末の控えへ移してコミットから落とし、
# directory marketplace の絶対パスは相対パスへ寄せること、checkout で戻ることを確かめる。

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/claude-settings-filter.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT HUP INT TERM
case "$(uname -s)" in
  # Claude Code が設定に書くのは C:/ 形式のパス。Git Bash の ln -s は既定ではコピーになる
  MINGW* | MSYS*) TMP=$(cygpath -m "$TMP"); export MSYS=winsymlinks:nativestrict ;;
esac
export XDG_STATE_HOME="$TMP/state"
export CLAUDE_CONFIG_DIR="$TMP/repo/claude"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null

# 既定が UTF-8 でない Windows の Python (3.14 以前) と同じ条件にする
export PYTHONUTF8=0

mkdir -p "$TMP/repo/claude" "$TMP/repo/agent-shared/bin" "$TMP/repo/agent-shared/kata/dist/claude"
cp "$REPO/agent-shared/bin/clean-claude-settings.py" "$REPO/agent-shared/bin/smudge-claude-settings.py" "$TMP/repo/agent-shared/bin/"
mkdir -p "$TMP/repo/agent-shared/hooks/lib"
cp "$REPO/agent-shared/hooks/lib/git_bash.py" "$TMP/repo/agent-shared/hooks/lib/"
printf 'claude/settings.json filter=claude-settings\n' >"$TMP/repo/.gitattributes"
git -C "$TMP/repo" init -q -b master
git -C "$TMP/repo" config user.name Test
git -C "$TMP/repo" config user.email test@example.invalid
git -C "$TMP/repo" config commit.gpgSign false
git -C "$TMP/repo" config filter.claude-settings.clean "python3 agent-shared/bin/clean-claude-settings.py"
git -C "$TMP/repo" config filter.claude-settings.smudge "python3 agent-shared/bin/smudge-claude-settings.py"
git -C "$TMP/repo" config filter.claude-settings.required true

cat >"$TMP/repo/claude/settings.json" <<EOF
{
  "model": "opus",
  "env": {"CLAUDE_CODE_GIT_BASH_PATH": "old/bash.exe", "KEEP": "yes"},
  "extraKnownMarketplaces": {
    "kata-local": {
      "source": {
        "source": "directory",
        "path": "$TMP/repo/agent-shared/kata/dist/claude"
      }
    }
  },
  "language": "これは日本語の設定"
}
EOF
git -C "$TMP/repo" add claude/settings.json
git -C "$TMP/repo" show :claude/settings.json >"$TMP/staged.json"
python3 - "$TMP/staged.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert "model" not in d, d
assert d["env"] == {"KEEP": "yes"}
path = d["extraKnownMarketplaces"]["kata-local"]["source"]["path"]
assert not path.startswith("/"), path
assert path == "../agent-shared/kata/dist/claude", path
PY
grep -q '"language": "これは日本語の設定"' "$TMP/staged.json"
[ "$(tr -cd '\r' <"$TMP/staged.json" | wc -c)" -eq 0 ] || { echo "NG: 改行が CRLF に変わった"; exit 1; }
grep -q '"model": "opus"' "$TMP/repo/claude/settings.json"
python3 -B "$TMP/repo/agent-shared/bin/smudge-claude-settings.py" --setup
cp "$TMP/repo/claude/settings.json" "$TMP/installed"
python3 -B "$TMP/repo/agent-shared/bin/smudge-claude-settings.py" --setup
cmp "$TMP/repo/claude/settings.json" "$TMP/installed"
python3 - "$TMP/installed" <<'PY'
import json, os, subprocess, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
assert data["env"]["KEEP"] == "yes" and data["model"] == "opus"
if os.name == "nt":
    subprocess.run([data["env"]["CLAUDE_CODE_GIT_BASH_PATH"], "-c", 'test -n "$BASH_VERSION"'], check=True)
PY
echo "ok: clean drops model and relativizes marketplace paths"

git -C "$TMP/repo" -c user.name=Test -c user.email=test@example.invalid commit -qm initial
rm "$TMP/repo/claude/settings.json"
git -C "$TMP/repo" checkout -- claude/settings.json
python3 - "$TMP/repo/claude/settings.json" <<'PY'
import json, os, subprocess, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("model") == "opus", d
assert d["env"]["KEEP"] == "yes"
if os.name == "nt":
    subprocess.run([d["env"]["CLAUDE_CODE_GIT_BASH_PATH"], "-c", 'test -n "$BASH_VERSION"'], check=True)
else:
    assert "CLAUDE_CODE_GIT_BASH_PATH" not in d["env"]
path = d["extraKnownMarketplaces"]["kata-local"]["source"]["path"]
assert path == "../agent-shared/kata/dist/claude", path
PY
grep -q '"language": "これは日本語の設定"' "$TMP/repo/claude/settings.json"
[ "$(tr -cd '\r' <"$TMP/repo/claude/settings.json" | wc -c)" -eq 0 ] || { echo "NG: 改行が CRLF に変わった"; exit 1; }
echo "ok: checkout restores the model from the local snapshot"

python3 - "$TMP/repo/claude/settings.json" <<'PY'
import json, sys
p = sys.argv[1]
d = json.load(open(p, encoding="utf-8"))
d["model"] = "sonnet"
open(p, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=2) + "\n")
PY
git -C "$TMP/repo" add claude/settings.json
git -C "$TMP/repo" show :claude/settings.json >"$TMP/staged2.json"
python3 - "$TMP/staged2.json" <<'PY'
import json, sys
assert "model" not in json.load(open(sys.argv[1], encoding="utf-8"))
PY
rm "$TMP/repo/claude/settings.json"
git -C "$TMP/repo" checkout -- claude/settings.json
grep -q '"model": "sonnet"' "$TMP/repo/claude/settings.json"
echo "ok: a later model change is snapshotted on add and restored on checkout"

# 控えの無い端末で、model を追跡していた版を書き出すと HEAD から控えを作って戻す。
rm -rf "$XDG_STATE_HOME/claude-settings"
printf 'claude/settings.json filter=claude-settings\n' >"$TMP/repo/.gitattributes"
git -C "$TMP/repo" -c filter.claude-settings.clean=cat add claude/settings.json
git -C "$TMP/repo" -c user.name=Test -c user.email=test@example.invalid commit -qm tracked-model
git -C "$TMP/repo" show HEAD:claude/settings.json >"$TMP/tracked.json"
grep -q '"model": "sonnet"' "$TMP/tracked.json"
rm "$TMP/repo/claude/settings.json"
git -C "$TMP/repo" checkout -- claude/settings.json
python3 - "$TMP/repo/claude/settings.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("model") == "sonnet", d
PY
[ "$(grep -c '"model":' "$TMP/repo/claude/settings.json")" = 1 ]
echo "ok: checkout of a version that still tracks model does not duplicate it"

# ~/.claude の個別リンク経由でも控えを取る (CLAUDE_CONFIG_DIR 未設定時)。
mkdir -p "$TMP/linkhome/.claude"
ln -s "$TMP/repo/claude/settings.json" "$TMP/linkhome/.claude/settings.json"
rm -rf "$XDG_STATE_HOME/claude-settings"
(cd "$TMP/repo" && env -u CLAUDE_CONFIG_DIR HOME="$TMP/linkhome" USERPROFILE="$TMP/linkhome" git add claude/settings.json)
python3 - "$XDG_STATE_HOME/claude-settings/model.json" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
assert d.get("model") == "sonnet", d
PY
echo "ok: per-entry link home snapshots the model without CLAUDE_CONFIG_DIR"
