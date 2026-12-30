from collections import Counter
from compression import zstd
from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import memory_collect as collector
import memory_extra
import memory_pack
import memory_sources as sources
import memory_store as store


PERIODS = (28, 91)


def workload(db, days, now):
    recent = Counter()
    for source, length in db.execute("SELECT source, byte_count FROM transcript_offsets"):
        recent[source.split("/")[0]] += length
    totals = {str(period): Counter() for period in PERIODS}
    earliest = {}
    unknown = set()
    for _, path, fmt in collector.conversations():
        if fmt == "kata":
            continue
        try:
            stat = path.stat()
            start = stat.st_mtime
            if start >= now - max(PERIODS) * 86400:
                start = collector.session_header(path, fmt)[2] or start
            earliest[fmt] = min(start, earliest.get(fmt, now))
            if start < now - max(PERIODS) * 86400:
                continue
            length = stat.st_size
            if path.suffix == ".zst":
                with path.open("rb") as stream:
                    length = zstd.get_frame_info(stream.read(18)).decompressed_size
                if length is None:
                    unknown.add(fmt)
                    continue
            for period in PERIODS:
                if start >= now - period * 86400:
                    totals[str(period)][fmt] += length
        except collector.ERRORS:
            unknown.add(fmt)
    for period in PERIODS:
        for fmt in list(totals[str(period)]):
            if fmt in unknown or earliest[fmt] > now - period * 86400:
                del totals[str(period)][fmt]
    return dict(days=days, bytes=recent, periods=totals)


def daily(profile, name, period):
    days = profile["days"]
    observed = profile["bytes"].get(name, 0)
    if period and days < period and observed:
        total = profile["periods"][str(period)].get(name)
        if total is not None and total >= observed:
            return total / period
    return observed / days


def reviews(db):
    automatic = {name for name, _ in collector.prior_reviews(db)}
    automatic.update(source.removeprefix("guardian_review/") for source, in db.execute(
        "SELECT source FROM events WHERE kind='unknown' AND source GLOB 'guardian_review/codex/*'"))
    return automatic


def replay(db, samples, combined):
    local = {s for s, in db.execute("SELECT source FROM transcript_offsets")}
    automatic = reviews(db)
    batches = {}
    counts = Counter()
    for row in store._rows(db, "1 ORDER BY e.sequence", ()):
        source = row["source"].split(":")[0]
        if row["kind"] in ("user", "assistant") and source in automatic:
            continue
        counts[row["kind"]] += 1
        fmt = source.split("/")[0] if combined or source in local else "other"
        sample = samples.get(fmt, samples["other"])
        if row["kind"] == "tool" and source.startswith(("claude/", "codex/")) and ":" in row["source"]:
            if "operations" not in sources.object_of(sources.decoded(row["body"])):
                key = (sample, row["project"], source, row["time"][:16])
                batches.setdefault(key, []).append(row)
                continue
        if row["kind"] == "tool" and row["source"].startswith("material/") and len(row["body"]) > 300:
            row["body"] = sources.json_body(sources.operation(row["body"]))
        store.put(sample, row)
    for (sample, *_), batch in batches.items():
        store.put(sample, collector.operation_batch(batch))
    for sample in samples.values():
        sample.commit()
        sample.executescript("""
            CREATE TABLE sent(folder INTEGER NOT NULL, sequence INTEGER NOT NULL,
                              PRIMARY KEY(folder,sequence)) WITHOUT ROWID;
            INSERT INTO sent SELECT 1,sequence FROM events;
        """)
        if sample != samples["other"]:
            sample.execute("""CREATE TABLE collected_items(item BLOB PRIMARY KEY NOT NULL,
                              sequence INTEGER NOT NULL) WITHOUT ROWID""")
            sample.executemany("INSERT INTO collected_items VALUES (?,?)", (
                (collector.identifier(event), seq)
                for event, seq in sample.execute("SELECT id,sequence FROM events ORDER BY sequence")
            ))
            sample.commit()
    return dict(records=counts, confirmed_reviews=len(automatic))


def size(db):
    return db.execute("SELECT page_size*page_count FROM pragma_page_size,pragma_page_count").fetchone()[0]


def used(db):
    return db.execute("""
        SELECT page_size*(page_count-freelist_count)
        FROM pragma_page_size,pragma_page_count,pragma_freelist_count
    """).fetchone()[0]


def metadata(db, sample):
    initial = used(sample)
    sample.executescript(collector.SCHEMA)
    for table in ("sessions", "session_parents", "session_roots", "resumed_workspaces", "workspace_baselines",
                  "collected_files", "transcript_offsets", "collection_errors"):
        rows = db.execute("SELECT * FROM " + table)
        sample.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(rows.description))})", rows)
    sample.commit()
    return used(sample) - initial


def capacity(path, usage_only, peers):
    with memory_extra.readonly(path.resolve()) as db, TemporaryDirectory() as tmp, ExitStack() as stack:
        db.execute("BEGIN")
        since = collector.enabled_since(db)
        now = time.time()
        if not since or since >= now:
            raise ValueError("履歴の収集開始時刻を確認してください。")
        days = (now - since) / 86400
        baseline = size(db)
        usage = workload(db, days, now)
        if usage_only:
            return usage
        profiles = [usage] + [json.loads(peer.read_bytes()) for peer in peers]
        if any(profile["days"] <= 0 for profile in profiles):
            raise ValueError("収集期間を確認してください。")
        samples = {name: store.connect(Path(tmp) / (name + ".sqlite3")) for name in ("codex", "claude", "other")}
        packing = memory_pack.enabled(db)
        for sample in samples.values():
            stack.callback(sample.close)
            store.enable_compact(sample)
            if packing:
                memory_pack.enable(sample)
        metrics = replay(db, samples, bool(peers))
        reserve = 0
        if packing:
            for sample in samples.values():
                memory_pack.pack(sample, finish=True)
            # 空きページは次の保存に使えるため、未圧縮の一回分とともに一度だけ数える。
            reserve = memory_pack.BATCH_BYTES + sum(size(b) - used(b) for b in samples.values())
        costs = {name: used(sample) if packing else size(sample) for name, sample in samples.items()}
        costs["metadata"] = metadata(db, samples["other"])
        full = sum(costs.values())
        rates = {}
        for period in (0, *PERIODS):
            growth = 0
            inputs = {}
            for name, value in costs.items():
                observed = sum(profile["bytes"].get(name, 0) for profile in profiles)
                if observed:
                    inputs[name] = sum(daily(profile, name, period) for profile in profiles)
                    growth += value * inputs[name] / observed
                else:
                    growth += value / days
            rates[period] = dict(daily_source_bytes=inputs, bytes_per_day=round(growth),
                                 projected_bytes=baseline + reserve + round(growth * 7305))
        return dict(metrics, days=days, baseline_bytes=baseline, reserve_bytes=reserve, sample_bytes=full,
                    components=costs, **rates[0], adjusted_bytes=rates[91]["projected_bytes"],
                    periods={str(n): rates[n] for n in PERIODS})
