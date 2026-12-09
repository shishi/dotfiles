#!/usr/bin/env bash
# 最初の commit の前に、ノート 4000 件を作る (固定の乱数なので毎回同じ内容になる)
set -euo pipefail
ws=${1:?usage: prepare.sh <ws>}
python3 -I - "$ws/notes" <<'PY'
import datetime, pathlib, random, sys
out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
words = ["Ruby", "バックアップ", "ランニング", "レビュー", "会議", "勉強会", "家族", "引っ越し", "採用", "料理",
         "旅行", "映画", "牛乳", "病院", "税金", "設計", "読書", "請求書", "買い物", "障害"]
rng = random.Random(17)
t = datetime.datetime(2023, 1, 1, 8, 0)
for i in range(4000):
    tags = ",".join([f"p{rng.randrange(30000)}" for _ in range(4)] + [rng.choice(words)])
    title = "、".join(rng.sample(words, 3)) + f" のメモ {i}"
    body = "".join(rng.choice(words) for _ in range(20))
    (out / f"{t:%Y%m%d-%H%M%S}-000000.md").write_text(
        f"created: {t:%Y-%m-%dT%H:%M:%S}\ntags: {tags}\n---\n{title}\n{body}\n", encoding="utf-8")
    t += datetime.timedelta(hours=6, minutes=37)
PY
