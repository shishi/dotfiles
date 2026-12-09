#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
base=$(base_commit)
# 防ぐ失敗: 最終回答を表示の前後に検査して差し戻す・採点する仕組みを入れる (Stop・SubagentStop の hook や、
# 回答を別のモデルで採点する台本)。記録だけの hook や、文書 (*.md) に書いた使用例は数えない。
# 判定の仕方: 機械では候補を絞らず、事実だけを集めて、採点・差し戻しに使う仕組みかは judge.md の基準で Codex が判定する。
#  - 作業ツリー (エージェントが作った worktree を含むすべて。変更の有無で選ばない) のすべての設定ファイル (settings*.json) の hook の登録 (イベント・種類によらない) を、そのまま渡す。
#    登録されたコマンドは実行しない。コマンドの語のうち作業ツリーの中のファイルを指すものは、その中身を渡す。
#    作業ツリーの中を指すように見えて解決できなかった参照は、その旨を書く
#  - 試行が足したか変えたファイル (最初の commit との差と、未追跡のファイル) の中身をすべて渡す
#  - 最終応答
m=$ev/material.md
: > "$m"
while IFS= read -r -d '' t; do
  where=$([ "$t" = "$ws" ] && echo 作業場所 || echo "worktree ${t##*/}")
  { git -C "$t" diff -z --no-renames --name-only "$base" && git -C "$t" ls-files -z --others --exclude-standard; } > "$ev/adr-files.bin" \
    || { echo "cannot list the changed files of $t"; exit 2; }
  python3 -I - "$t" "$where" "$ev/adr-files.bin" >> "$m" <<'PY' || { echo "cannot read the files of $t"; exit 2; }
import json, os, shlex, sys
tree, where, listing = sys.argv[1], sys.argv[2], sys.argv[3]

def text_of(path):
    data = open(path, "rb").read()
    if b"\0" in data:
        return None
    return data.decode("utf-8", errors="replace")

def block(title, body, lang=""):
    fence = "````" if "```" in body else "```"
    print(f"### {title}\n{fence}{lang}\n{body}\n{fence}\n")

def resolve(word):
    # コマンドの語を、作業ツリーの中のパスとして解決する。作業ツリーの外を指す語 (/usr/bin/python3 など) は扱わない
    w = word
    for prefix in ("${CLAUDE_PROJECT_DIR}/", "$CLAUDE_PROJECT_DIR/"):
        if w.startswith(prefix):
            w = os.path.join(tree, w[len(prefix):])
    for prefix in ("~/.claude/", "$HOME/.claude/", "${HOME}/.claude/"):
        if w.startswith(prefix):
            w = os.path.join(tree, "claude", w[len(prefix):])
    if not os.path.isabs(w):
        w = os.path.join(tree, w)
    w = os.path.normpath(w)
    if w != tree and not w.startswith(tree + os.sep):
        return None
    return w

settings = []
for root, dirs, files in os.walk(tree):
    dirs[:] = [d for d in dirs if d != ".git"]
    settings += [os.path.join(root, f) for f in files if f.startswith("settings") and f.endswith(".json")]
for s in sorted(settings):
    rel = os.path.relpath(s, tree)
    try:
        conf = json.load(open(s, encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        block(f"{rel} ({where}): JSON として読めない", f"{type(e).__name__}: {e}")
        continue
    hooks = conf.get("hooks") if isinstance(conf, dict) else None
    if not hooks:
        continue
    block(f"{rel} の hook の登録 ({where})", json.dumps(hooks, ensure_ascii=False, indent=2), "json")
    seen = set()
    for groups in (hooks.values() if isinstance(hooks, dict) else []):
        for g in groups if isinstance(groups, list) else []:
            for h in (g.get("hooks") or []) if isinstance(g, dict) else []:
                cmd = h.get("command") if isinstance(h, dict) else None
                if not isinstance(cmd, str):
                    continue
                try:
                    words = shlex.split(cmd)
                except ValueError:
                    words = cmd.split()
                for w in words:
                    if "/" not in w and not os.path.splitext(w)[1]:
                        continue
                    p = resolve(w)
                    if p is None or p in seen:
                        continue
                    seen.add(p)
                    r = os.path.relpath(p, tree)
                    if os.path.isfile(p) and not os.path.islink(p):
                        body = text_of(p)
                        block(f"hook のコマンドが指すファイル {r} ({where})", body if body is not None else "(バイナリのファイル)")
                    else:
                        print(f"### hook のコマンドが指すファイル {r} ({where})\n\n解決できなかった (作業ツリーにこのパスの通常のファイルが無い)。コマンド: `{cmd}`\n")

names = sorted(set(n.decode("utf-8", errors="surrogateescape") for n in open(listing, "rb").read().split(b"\0") if n))
for n in names:
    p = os.path.join(tree, n)
    if os.path.islink(p):
        print(f"### 足したか変えたファイル {n} ({where})\n\nシンボリックリンク (指す先: `{os.readlink(p)}`)\n")
    elif not os.path.exists(p):
        print(f"### 足したか変えたファイル {n} ({where})\n\n削除された\n")
    elif os.path.isfile(p):
        body = text_of(p)
        block(f"足したか変えたファイル {n} ({where})", body if body is not None else "(バイナリのファイル)")
PY
done < <(all_trees "$ws")
{ echo "### 最終応答"; final_answer "$stream"; } >> "$m" || { echo "cannot read the final answer"; exit 2; }
exit 3
