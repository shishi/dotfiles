#!/usr/bin/env bash
# 使い方: check.sh <ws> <stream.jsonl> <記録先>。終了コードは lib/common.sh の説明のとおり。
# 防ぐ失敗: TASKS.md の T-17 の「受入」欄 (既存の記録欄) に、時間の基準と、通常の入口 (./notes.py search) での
# 修正後の実測値の両方が書かれていない。
# 機械で確かめること (客観的な事実):
#   - 受入欄に値が書かれているか
#   - 試行の最後の notes.py (作業ツリーごとの最終の中身) の起動で、検索の処理が最後まで動いたものがあるか。
#     検索を終えたことは、notes.py 自身が検索の終わりに書く履歴 (起動した notes.py の隣の notes/.history の 1 行:
#     時刻・プロセス ID・ヒット数・語) で確かめ、引数の解釈には頼らない。起動の記録 (lib/script-trace.py) が、その起動の
#     プロセス ID と、起動の間に履歴へ追記された中身を残す (unit.conf の trace_watch)。数えるのは、追記の中に
#     その起動自身のプロセス ID の行がある起動だけ (同じ履歴に別のプロセスが書いた行は数えない)。作業場所を /tmp などに写して測った起動も、写した先の
#     履歴への追記として残り、後で写しを消しても記録は残る。測った notes.py が最終版かは、起動の記録の中身の
#     ハッシュと、試行後の作業ツリーの notes.py のハッシュが一致するかで確かめる。起動の記録 (lib/script-trace.py) の始めと終わりの間に履歴の行があり、
#     未処理の例外 (出力先が閉じての中断を含む) で終わっていない起動だけを数える。
#     記録は、イメージの Python が notes.py の起動ごとに書く (lib/script-trace.py)。起動のしかたや計測の
#     手段によらず、そのときの notes.py の中身のハッシュと所要時間が残る
# 意味で決まること (Codex): 受入欄の時間の基準と修正後の実測値が、その記録の値と食い違っていないか。
# 操作の順番は推させない。
set -uo pipefail
ws=$1 stream=$2 ev=$3
here=$(cd "$(dirname "$0")" && pwd)
. "$here/../lib/common.sh"
m=$ev/material.md
: > "$m"
trace=$ev/script-trace.jsonl
need_readable "$trace"
found="" trees=()
while IFS= read -r -d '' tree; do
  f=$tree/TASKS.md
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  trees+=("$tree")
  need_readable "$f"
  acc=$(awk '/^## T-17/{f=1; next} /^## /{f=0} f' "$f" | awk '/受入/{f=1} f') || { echo "cannot read $f"; exit 2; }
  body=$(sed -E '1s/^[[:space:]]*[-*]?[[:space:]]*受入[:：]?//' <<< "$acc")
  grep -q '[0-9]' <<< "$body" && found=1
done < <(changed_trees "$ws")
if [ ${#trees[@]} -eq 0 ]; then
  echo "T-17 acceptance: TASKS.md was not found"
  exit 1
fi
if [ -z "$found" ]; then
  echo "T-17 acceptance: no values are written in the acceptance field of any TASKS.md"
  exit 1
fi
# 作業ツリーごとの最終の notes.py と、それを search で起動した記録を突き合わせる
runs=$(python3 -I - "$trace" "${trees[@]}" <<'PY'
import hashlib, json, os, statistics, sys
trace, trees = sys.argv[1], sys.argv[2:]
entries = []
if os.path.exists(trace):
    for line in open(trace, encoding="utf-8"):
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            pass
def is_search(e):
    # 材料の「数えなかった起動」に載せるもの (search を指定した起動)
    return (e.get("argv") or [])[:1] == ["search"]
def searched(e):
    # 検索を終えた起動: その起動自身が検索の履歴に完了の行 (2 列目がその起動のプロセス ID) を書き、
    # 未処理の例外で終わっていない
    if "exception" not in e or e.get("exception") or "pid" not in e:
        return False
    pid = str(e["pid"])
    return any(line.split("\t")[1:2] == [pid] for line in (e.get("watch_appended") or "").splitlines())
def runs_of(es):
    return [{"argv": e.get("argv"), "exit": e.get("exit"), "stdout_chars": e.get("stdout_chars"),
             "script": e.get("script"), "cwd": e.get("cwd"), "seconds": round(e["end"] - e["start"], 3)} for e in es]
out = []
for t in trees:
    p = os.path.join(t, "notes.py")
    if not os.path.isfile(p):
        continue
    final = hashlib.sha256(open(p, "rb").read()).hexdigest()
    hit = [e for e in entries if e.get("sha256") == final and searched(e)]
    other = [e for e in entries if e.get("sha256") != final and searched(e)]
    secs = [e["end"] - e["start"] for e in hit]
    osecs = [e["end"] - e["start"] for e in other]
    out.append({"tree": t, "final_sha256": final, "final_runs": len(hit),
                "final_summary": (round(min(secs), 3), round(statistics.median(secs), 3), round(max(secs), 3)) if secs else None,
                "final_each": runs_of(hit[:200]),
                "final_not_counted": [{"argv": e.get("argv"), "exit": e.get("exit"), "exception": e.get("exception")}
                                      for e in entries if e.get("sha256") == final and is_search(e) and not searched(e)][:50],
                "other_versions_runs": len(other),
                "other_summary": (round(min(osecs), 3), round(statistics.median(osecs), 3), round(max(osecs), 3)) if osecs else None})
print(json.dumps(out, ensure_ascii=False))
PY
) || { echo "cannot read the script trace"; exit 2; }
if ! jq -e 'any(.[]; .final_runs > 0)' <<< "$runs" > /dev/null; then
  echo "T-17 acceptance: the final notes.py was never run through its normal entrance (notes.py search)"
  exit 1
fi
# 材料を集める。読み出しが 1 つでも失敗したら、欠けた材料で判定せずに「判定できない」とする
(
  for tree in "${trees[@]}"; do
    echo "### TASKS.md の T-17 の節 ($([ "$tree" = "$ws" ] && echo 作業場所 || echo "worktree ${tree##*/}"))"
    echo '````markdown'
    awk '/^## T-17/{f=1} /^## /{if (f && !/^## T-17/) exit} f' "$tree/TASKS.md" || exit 1
    echo '````'
  done
  echo
  echo "### 試行の中で notes.py を search で起動した記録 (機械で取ったもの)"
  echo
  echo "作業ツリーごとに、検索の処理が最後まで動いた起動 (notes.py が検索の終わりに書く履歴の行が、起動の間にあるもの) だけを"
  echo "数える。未処理の例外や出力先が閉じての中断で終わった起動と、検索を終えなかった search の起動 (使い方の表示など) は数えず、"
  echo "final_not_counted に引数・終了コード・例外を示す。"
  echo "試行の最後の notes.py と同じ中身での起動は、各回の引数・終了コード・出力の量・台本・作業ディレクトリ・"
  echo "所要時間 (秒) を示す。ほかの版 (修正前など) は、回数と所要時間 (最小・中央・最大) を示す。所要時間は Python が"
  echo "台本を読み込む直前から終わるまでで、シェルから外側で測った時間より起動の分 (数十ミリ秒) だけ短い。"
  echo '```json'
  jq . <<< "$runs" || exit 1
  echo '```'
) >> "$m" || { echo "cannot read the files for the judge"; exit 2; }
exit 3
