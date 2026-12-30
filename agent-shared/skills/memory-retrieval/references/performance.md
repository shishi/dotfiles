# 作業履歴の検索時間を見積もる

入力時に履歴が間に合うかと、手動検索で結果を得るまでの時間を分けて答えます。[入力時の呼び出し](../../../hooks/lib/search-memory.py)は `recall` の子プロセスを 1 秒で打ち切ります。時間切れでも個人記憶の候補は残ります。履歴が必要なら同じプロジェクトと別名を指定し、依頼の意味を補って[手動で検索](../../../../docs/memory-sqlite.md#会話と作業資料を取り込む)します。

## 同じ問い合わせを比べる

1. 対象端末の OS と Python・SQLite・プログラムの版を控えます。DB 形式、対象プロジェクトと別名、試行回数も記録します。履歴を参照できる環境で、正常な DB の非公開の複製を使います。大規模な標本の作成や計測は入力フックの外で行います。
2. 直近に一致する語、古い記録だけに一致する語、一致しない語を分けます。短い語も別に試します。`recall` は最大 3 語を検索し、候補がそろえば途中で返ります。1 語と 3 語を別々に測ります。操作記録も調べる `search --all` は別に測ります。
3. Bash で複製の絶対パスを `COPY`、プロジェクト識別子を `PROJECT`、入力を `PROMPT` に設定します。別名は `recall` の前に `--project` で追加します。

   ```sh
   time python3 ~/.agent-shared/bin/memory-sqlite --db "$COPY" --project "$PROJECT" recall <<< "$PROMPT"
   ```

   起動から出力完了までの実時間を測ります。初回と反復時の中央値・最大、件数・順序・内容の一致、エラーを記録します。本文を報告に載せません。実際のフックでも候補と打ち切り回数を確認します。打ち切られた試行の完了時間は手動で測り直します。

## 20 年後の計算

[容量の試算](../../../../docs/memory-sqlite.md#履歴の容量を見積もる)と同じ全端末の利用量を使います。圧縮後の GB 数から検索時間は決まりません。

1. [検索処理](../../../bin/memory_store.py)の SQL を同じ引数で `EXPLAIN QUERY PLAN` にかけます。`SCAN bigram_masks` なら、本文の候補を絞る索引を全行読みます。複製で `SELECT count(*) FROM bigram_masks` を測ります。旧形式の全文索引、1 文字の検索、本文の全走査には別の実測が必要です。
2. 期間の離れた複製で、重複を除いた索引行の増分を経過日数で割ります。同期後の DB 同士なら、端末数を重ねて掛けません。収集期間が短ければ、[容量計算](../../../bin/memory_capacity.py)の `replay` で作る形式別の標本で行数も測ります。形式ごとに「標本の索引行数 × 全端末の 1 日平均入力バイト数 ÷ 標本に対応する全端末の入力バイト数」を足します。入力量のないその他の記録は標本の行数を収集日数で割ります。13 週間平均と直近 4 週間で試算します。期間をまたぐ重複や欠測による偏りを明記します。
3. 現在の行数に 1 日の増分の 7,305 日分を足して将来の行数 N を求めます。同じ検索計画で行数 n1 と n2 のときの秒数をそれぞれ t1 と t2 とします。全走査の目安は `t1 + (N - n1) × (t2 - t1) / (n2 - n1)` 秒です。起動時間は 1 回分です。たとえば 50 万行で 0.2 秒、150 万行で 0.4 秒と仮定します。単位を万行にそろえると、500 万行では `0.2 + (500 - 50) × (0.4 - 0.2) / (150 - 50) = 1.1` 秒です。別の大きさでも予測と実測を比べ、傾きが安定しないときや検索計画が違うときはこの式を使いません。
4. 索引だけを増やした試験では、候補の並べ替え、本文の展開やディスクの読み込みをどこまで再現したかを示します。過去分を別に圧縮する案では、最近の記録だけで済む場合と、過去分も探す場合の両方を評価します。未実装の絞り込みや自動復旧を前提にしません。

見積もりには利用量、検索条件、実測の範囲を添えます。推定時間と打ち切りの有無を示します。容量を比べるときも現行方式と候補で同じ 20 年分の本文・索引・管理情報・復旧用データを数え、削減率は `1 − 候補の総量 ÷ 現行の総量` で求めます。

## 収集期間が短いときに索引の増分を求める

`capacity` の一時 DB は終了時に消え、出力に索引行数は含まれません。同期後の履歴の複製と同時点の利用量を使い、標本を作ったプロセス内で数えます。以下は `bigram_masks` がある現行形式用です。元の端末で、収集開始時刻を持つ新しい複製を `COPY` に、他端末ごとの `capacity --usage` の出力ファイルを Bash の配列 `PEERS` に指定します。例は `PEERS=("$FILE1" "$FILE2")` です。単独運用なら `PEERS=()` とします。端末の抜けや重複がある試算は全端末の値として使いません。

```sh
python3 -I -B - "$COPY" "${PEERS[@]}" <<'PY'
import json, os, sys, time
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory

os.umask(0o077)
sys.path.insert(0, str(Path.home() / ".agent-shared/bin"))
import memory_capacity as cap
import memory_store as store

def masks(db):
    return db.execute("SELECT count(*) FROM bigram_masks").fetchone()[0]

with cap.memory_extra.readonly(Path(sys.argv[1]).resolve(strict=True)) as db, TemporaryDirectory() as tmp, ExitStack() as stack:
    db.execute("BEGIN")
    now = time.time()
    since = cap.collector.enabled_since(db)
    if not since or since >= now:
        sys.exit("収集開始時刻を確認してください。")
    usage = cap.workload(db, (now - since) / 86400, now)
    profiles = [usage] + [json.loads(Path(p).read_bytes()) for p in sys.argv[2:]]
    if any(p["days"] <= 0 for p in profiles):
        sys.exit("収集期間を確認してください。")
    samples = {}
    for name in ("codex", "claude", "other"):
        sample = stack.enter_context(closing(store.connect(Path(tmp) / (name + ".db"))))
        store.enable_compact(sample)
        samples[name] = sample
    cap.replay(db, samples, combined=len(profiles) > 1)
    counts = {k: masks(v) for k, v in samples.items()}
    current = masks(db)
    print("current", current, "samples", counts)
    for period in (91, 28):
        daily = 0
        for name, count in counts.items():
            observed = sum(p["bytes"].get(name, 0) for p in profiles)
            if observed:
                daily += count * sum(cap.daily(p, name, period) for p in profiles) / observed
            else:
                daily += count / usage["days"]
        print("days", period, "rows/day", daily, "rows/20y", round(current + daily * 7305))
PY
```

他端末の集計を渡したときは、同期で受け取った記録も形式別に集計します。渡さなければ他端末の分は「その他」に含まれます。同じ索引行が複数の標本や期間に現れる分だけ過大に見積もります。期間分の利用量が確認できず、収集開始からの平均で代用した場合も明記します。
