# 破損した記憶や履歴を復旧する

## 対象を特定して保全する

個人記憶・メモ・文書は `personal.sqlite3`、作業履歴は `history.sqlite3` です。既定の場所は `~/.local/state/agent-memory/` です。実行ユーザー、ホーム、実パスを確認します。権限と空き容量、ロックの有無、対応する DB 形式も調べます。履歴の参照が無効な環境では取得しません。`memory-sqlite doctor` が検査するのは一時 DB です。検索の時間切れや同期先の切断だけでは復旧に進みません。

1. 復旧する端末と DB を絞ります。設定と稼働状態を控え、対象への書き込みと新しい接続を止めます。[定時同期と整理](../../automate-memory-sync/SKILL.md#登録と実行結果を確かめる)のうち関係するもの、他端末からの SSH 同期、実行中の処理も確認します。個人記憶は保存処理と受付記録も保全します。`memory-save status` は未着手の保存を実行することがあります。
2. 履歴は[収集](../../../../docs/memory-sqlite.md#作業履歴の収集を始める)も止めます。Linux はユーザーの `memory-collector.timer` と `memory-collector.service` の両方、macOS は launchd の `local.agent-memory-collector`、Windows はタスク スケジューラの `AgentMemoryCollector-利用者のSID` を確認します。手動の `watch` も対象です。資料の収集だけを止めても会話の収集は続きます。
3. 全接続が閉じたら、所有者だけが読める別の場所に一式保全します。DB 本体に加え、残っている付随ファイル（`-wal`・`-shm`・`-journal`）も含めます。個人記憶では `personal.active` と `save-receipts` も保全します。元と控えのサイズとハッシュを照合し、作業にはさらに別のコピーを使います。作業用でも DB 本体と付随ファイルは名前を変えず同じディレクトリに置きます。異なる時点の DB と WAL を混ぜません。[SQLite の破損原因](https://www.sqlite.org/howtocorrupt.html)も参照してください。

## 戻す候補を隔離して調べる

バックアップの出所・取得時刻・対象端末を確認します。端末固有の収集位置や同期状態もあるので、別端末の DB で丸ごと置き換えません。バックアップ以降の更新と未同期分、競合や保留を元の控え・他端末・原資料と照合します。同期先の最新状態と、過去版を含むバックアップは別物です。

次は Bash で、復旧候補のコピーの絶対パスを `COPY` に指定して実行します。Python 3.14 以降と配備済みの読み取り処理を使います。成功時の出力は件数だけです。失敗、種類の違い、予定外の空 DB は切り替えずに原因を調べます。

```sh
python3 -I -B - "$COPY" <<'PY'
import hashlib, sqlite3, sys
from functools import lru_cache, partial
from contextlib import closing
from pathlib import Path

root = Path.home() / ".agent-shared"
sys.path[:0] = [str(root / "bin"), str(root / "hooks/lib")]
import memory_store as history
import personal_memory as personal

path = Path(sys.argv[1]).resolve(strict=True)
with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("BEGIN")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
        sys.exit("SQLite の整合性を確認できません。")
    app, version = db.execute("SELECT application_id,user_version FROM pragma_application_id,pragma_user_version").fetchone()
    if app == personal.APPLICATION_ID and version == 1:
        personal.current(db)
        for count, (rev,) in enumerate(db.execute("SELECT revision FROM revisions"), 1):
            personal.read(db, rev)
        print("revisions", count)
    elif history.supported(app, version):
        sql = "SELECT number,digest,compressed,NULL FROM bodies"
        if history.compact(db):
            sql = "SELECT number,digest,compressed,dictionary FROM bodies LEFT JOIN dictionary_uses USING(number)"
        lookup = lru_cache(maxsize=8)(partial(history.dictionary, db))
        count = 0
        for count, (number, digest, data, base) in enumerate(db.execute(sql), 1):
            raw = history.unpack_body(db, data, base, lookup)
            if hashlib.sha256(raw).digest() != digest:
                sys.exit("履歴本文のハッシュが一致しません。")
            if number < 0:
                import memory_parity
                check, = db.execute("SELECT protection FROM dictionary_protection WHERE number=?", (number,)).fetchone()
                if memory_parity.protect(data) != check:
                    sys.exit("共有辞書の復元用データが一致しません。")
            else:
                raw.decode("utf-8")
        print("bodies", count, "events", db.execute("SELECT count(*) FROM events").fetchone()[0])
    else:
        sys.exit("対象外の DB 形式です。")
PY
```

共有辞書を使う履歴では、本文のほかに辞書も `bodies` の検査件数に含まれます。圧縮した辞書の中で連続した 4,096 バイト以内のデータが壊れた場合、復元用データが正常なら検索時に辞書をメモリー上で復元し、ハッシュを照合します。ファイルは修復されません。SQLite の構造や辞書の長さが壊れた場合も対象外です。検索できても上の全件検査に失敗したバックアップは採用しません。

この検査では、消えた行や検索漏れまでは分かりません。次の操作は候補の複製で試します。読み書きの試験に使ったコピーを本番に戻しません。

- **個人記憶**。隔離したホームの既定の場所に DB と空の `personal.active` を置きます。権限を確認し、`memory-sqlite status` で `primary` が `true` であることを確かめます。版、文書数、決定数を控えと照合します。`revisions` と `checkout` で旧版も確認し、メモ・文書の原文と名前を照合します。正常な DB で編集だけを取り消す場合は[過去版の復元](../../../../docs/memory-sqlite.md#個人記憶を復旧する)を使います。`restore` は全体を新しい版として保存するので、他の変更も戻る範囲を先に確認します。
- **作業履歴**。`memory-sqlite --db "$COPY" --project "$PROJECT" search "$QUERY"` と `search --all "$QUERY"` で既知の会話と操作を調べ、件数・ID・時刻・原文を控えと照合します。収集開始時刻、未収集分、決定の親子関係も確認します。存在しないパスや空ファイルを指定すると空の DB が作られる場合があります。

正常なバックアップがなければ、残ったコピーや他端末から照合できた分を別の DB に復元します。[SQLite の救出処理](https://www.sqlite.org/recovery.html)は欠落や削除済みの行の混入が起こり得るので、救出物をそのまま同期しません。

### 圧縮した過去の履歴を検証する場合だけ

共有辞書の保護データで SQLite のページや索引は修復できません。DB の整合性検査に失敗した場合は、検証済みのバックアップを使います。

## 切り替えと再開

1. 復旧できる時点と差分を示します。未確認の欠落や上書きが残る場合は切り替えません。切り替えが承認されたら、交換する DB とその付随ファイルだけを退避し、検証した候補を元の実パスに配置します。個人記憶の `save-receipts` と `personal.active` は元の場所に残します。`personal.active` だけが欠けている場合は、既存 DB を検証した上で所有者だけが読み書きできる空ファイルを作ります。DB の交換は不要です。
2. 個人記憶は `memory-sqlite status` と `memory-sqlite revisions` を確認します。保存の結果をコマンドで照会する前に、停止後の控えの `save-receipts/ID/` を読みます。`result` があれば結果を確認し、保存済みなら記載の版と本文を照合します。`result` がなく `running` が残る場合は中断時の入力を再実行せず、反映を確認します。`request` だけが残る未着手分は元の入力・対象・基準版を復旧後の内容と比較し、安全に反映できる場合だけ [`memory-save status ID`](../../capturing-memory/SKILL.md#保存の開始と確認) で引き取ります。保存済みの版がないときや競合時は、未反映分を照合してから再保存します。
3. 履歴は `memory-sqlite` の `--db`、フック・収集・同期の `AGENT_HISTORY_DB` と各ジョブの実行環境を照合します。シェルの環境変数だけでは別プロセスの参照先は変わりません。通常の取得経路で再確認し、元から有効な保存・収集だけを再開します。次の保存結果を読み戻します。
4. 未反映の差分を保全して照合し、[同期](../../memory-sync/SKILL.md#完了を確認する)は最後に再開します。端末ごとに一致・保留・欠落を報告します。切り替え後に異常があれば再度停止し、新たな書き込みも別に保全します。直前の正常な一式に戻せない場合は、壊れた DB で処理を再開しません。
