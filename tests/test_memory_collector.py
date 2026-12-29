from compression import zstd
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest


BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"


class Fixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.db = self.home / ".local/state/agent-memory/history.sqlite3"
        self.repo = self.home / "dev/src/example.org/team/sample"
        self.repo.mkdir(parents=True)
        self.codex = self.home / ".codex/sessions/year/rollout.jsonl"
        self.claude = self.home / ".claude/projects/example/conversation/subagents/agent-child.jsonl"
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home),
                        XDG_STATE_HOME=str(self.home / ".local/state"), GHQ_ROOT=str(self.home / "dev/src"),
                        AGENT_MEMORY_DIR=str(self.home / ".agent-shared/memory"),
                        CODEX_HOME=str(self.home / ".codex"), CLAUDE_CONFIG_DIR=str(self.home / ".claude"))
        self.env.pop("AGENT_HISTORY_DB", None)
        self.env["XDG_DATA_HOME"] = str(self.home / ".local/share")

    def write(self, file, *records):
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("a", encoding="utf-8") as stream:
            for record in records:
                print(json.dumps(record), file=stream)

    def collect(self, *args, code=0):
        result = subprocess.run([sys.executable, "-B", BIN / "memory-collector", *args],
                                cwd=self.repo, env=self.env, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, code, result.stderr)
        return json.loads(result.stdout)

    def events(self):
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        return sorted((project, kind, zstd.decompress(data).decode()) for project, kind, data in db.execute(
            "SELECT project, kind, compressed FROM events JOIN bodies ON number=body"))

class Activation(Fixture):
    def test_existing_database_recognizes_size_unknown_archives_without_confusing_them_with_appends(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "prior", "cwd": str(self.repo)}})
        since = self.collect("enable")["since"]
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DROP TABLE earlier_transcripts")
        self.collect("once")
        self.write(self.codex.with_name("new.jsonl"),
                   {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(self.repo)}})
        archive = self.home / ".codex/archived_sessions/rollout.jsonl.zst"
        archive.parent.mkdir()
        with zstd.open(archive, "wb") as stream:
            stream.write(self.codex.read_bytes())
        self.assertIsNone(zstd.get_frame_info(archive.read_bytes()).decompressed_size)
        self.codex.unlink()
        folder = self.repo / "docs/plans"
        folder.mkdir(parents=True)
        (folder / "new.md").write_text("available")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(self.collect("status")["since"], since)
        with zstd.open(archive, "ab") as stream:
            stream.write(b'{"type":"response_item"}\n')
        (folder / "later.md").write_text("ambiguous")
        self.assertEqual(self.collect("once")["added"], 0)

    def test_new_parent_does_not_end_an_unfinished_tool(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "prior", "cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "custom_tool_call", "call_id": "c"}})
        self.collect("enable")
        self.write(self.codex.with_name("new.jsonl"), {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        folder = self.repo / "docs/plans"
        folder.mkdir(parents=True)
        (folder / "unattributed.md").write_text("old")
        self.assertEqual(self.collect("once")["added"], 0)
        self.write(self.codex.with_name("next.jsonl"), {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        (folder / "during.md").write_text("during")
        self.assertEqual(self.collect("once")["added"], 0)
        self.write(self.codex, {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c"}})
        time.sleep(0.05)  # Windows では続けて作ったファイルの時刻が同じになり、前後を区別できないことがある。
        self.write(self.codex.with_name("after.jsonl"), {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        (folder / "later.md").write_text("later")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([e[2] for e in self.events()], ["later"])

    def test_invalid_old_tail_does_not_interrupt_materials_in_another_project(self):
        other = self.repo.parent / "other"
        other.mkdir()
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "prior", "cwd": str(other)}})
        with self.codex.open("a") as stream:
            stream.write('{"unfinished"')
        self.collect("enable")
        self.write(self.codex.with_name("new.jsonl"), {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        folder = self.repo / "docs/plans"
        folder.mkdir(parents=True)
        (folder / "new.md").write_text("new")
        self.assertEqual(self.collect("once")["added"], 1)

    def test_old_tool_in_progress_excludes_anonymous_material_until_a_new_parent_after_completion(self):
        for provider in ("codex", "claude", "opencode", "antigravity"):
            with self.subTest(provider=provider):
                f = Fixture()
                f.setUp()
                self.addCleanup(f.doCleanups)
                if provider == "codex":
                    f.write(f.codex, {"type": "session_meta", "payload": {"id": "old", "cwd": str(f.repo)}},
                            {"type": "response_item", "payload": {"type": "function_call", "call_id": "a"}})
                elif provider == "claude":
                    f.write(f.home / ".claude/sessions/active.json", {"sessionId": "conversation", "pid": os.getpid()})
                    f.write(f.claude, {"type": "assistant", "cwd": str(f.repo),
                            "message": {"content": [{"type": "tool_use", "id": "a"}]}})
                    if os.name == "posix":
                        f.write(f.claude.parents[2] / "ended.jsonl", {"type": "assistant", "cwd": str(f.repo),
                                "message": {"content": [{"type": "tool_use", "id": "ended"}]}})
                elif provider == "opencode":
                    file = f.home / ".local/share/opencode/opencode.db"
                    file.parent.mkdir(parents=True)
                    db = sqlite3.connect(file)
                    self.addCleanup(db.close)
                    db.executescript("""
                      CREATE TABLE session_v2(id,directory,time_created,parent_id,fork_session_id);
                      CREATE TABLE session_message(id,session_id,type,time_created,data);
                      CREATE TABLE session_part(message_id,session_id,ordinal,type,time_created,data);
                      INSERT INTO session_part VALUES ('msg','old',0,'tool',0,'{"state":{"status":"running"}}');
                    """)
                    db.execute("INSERT INTO session_v2 VALUES ('old',?,0,NULL,NULL)", (str(f.repo),))
                    db.commit()
                else:
                    root = f.home / ".gemini/antigravity-cli"
                    f.write(root / "brain/old/.system_generated/logs/transcript_full.jsonl",
                            {"created_at": "2020-01-01T00:00:00Z", "status": "RUNNING"})
                    db = sqlite3.connect(root / "conversation_summaries.db")
                    self.addCleanup(db.close)
                    db.execute("CREATE TABLE conversation_summaries(conversation_id,workspace_uris,parent_conversation_id,status,not_fully_idle,killed)")
                    db.execute("INSERT INTO conversation_summaries VALUES ('old',?,NULL,'CASCADE_RUN_STATUS_RUNNING',1,0)",
                               (json.dumps([f.repo.as_uri()]),))
                    db.commit()
                f.collect("enable")
                f.write(f.codex.with_name("new.jsonl"),
                        {"type": "session_meta", "payload": {"id": "new", "cwd": str(f.repo)}})
                plans = f.repo / "docs/plans"
                plans.mkdir(parents=True)
                (plans / "anonymous.md").write_text("old tool output")
                (plans / "allowed.md").write_text("---\nsession_id: new\n---\nallowed")
                self.assertEqual(f.collect("once")["added"], 1)
                f.write(f.codex.with_name("second.jsonl"),
                        {"type": "session_meta", "payload": {"id": "second", "cwd": str(f.repo)}})
                (plans / "anonymous-2.md").write_text("old tool output")
                self.assertEqual(f.collect("once")["added"], 0)
                if provider == "codex":
                    f.write(f.codex, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "a"}})
                elif provider == "claude":
                    f.write(f.claude, {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "a"}]}})
                elif provider == "opencode":
                    db.execute("""UPDATE session_part SET data='{"state":{"status":"completed"}}'""")
                    db.commit()
                else:
                    db.execute("UPDATE conversation_summaries SET status='CASCADE_RUN_STATUS_IDLE', not_fully_idle=0")
                    db.commit()
                f.collect("once")
                f.write(f.codex.with_name("after.jsonl"),
                        {"type": "session_meta", "payload": {"id": "after", "cwd": str(f.repo)}})
                (plans / "after.md").write_text("after")
                f.collect("once")
                self.assertCountEqual([e[2].splitlines()[-1] for e in f.events()], ["allowed", "after"])

    def test_archiving_an_unchanged_session_does_not_exclude_unrelated_work(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "prior", "cwd": str(self.repo)}})
        self.collect("enable")
        self.write(self.codex.with_name("new.jsonl"),
                   {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(self.repo)}})
        archive = self.home / ".codex/archived_sessions/rollout.jsonl.zst"
        archive.parent.mkdir()
        archive.write_bytes(zstd.compress(self.codex.read_bytes()))
        self.codex.unlink()
        note = self.repo / "docs/plans/fresh.md"
        note.parent.mkdir(parents=True)
        note.write_text("available")
        self.assertEqual(self.collect("once")["added"], 1)

    def test_resumed_old_conversations_limit_notes_to_known_sessions_in_the_same_workspace(self):
        for provider in ("codex", "claude", "opencode", "antigravity"):
            with self.subTest(provider=provider):
                fixture = Fixture()
                fixture.setUp()
                self.addCleanup(fixture.doCleanups)
                home, repo = fixture.home, fixture.repo
                other = repo.parent / "other"
                other.mkdir()
                old = fixture.codex
                if provider == "codex":
                    fixture.write(old, {"type": "session_meta", "payload": {"id": "old", "cwd": str(repo)}})
                elif provider == "claude":
                    old = fixture.claude.parents[2] / "old.jsonl"
                    fixture.write(old, {"type": "user", "cwd": str(repo), "sessionId": "old"})
                elif provider == "opencode":
                    old = home / ".local/share/opencode/opencode.db"
                    old.parent.mkdir(parents=True)
                    db = sqlite3.connect(old)
                    self.addCleanup(db.close)
                    db.executescript("""
                      CREATE TABLE session_v2(id,directory,time_created,parent_id,fork_session_id);
                      CREATE TABLE session_message(id,session_id,type,time_created,data);
                      CREATE TABLE session_part(message_id,session_id,ordinal,type,time_created,data);
                    """)
                    db.execute("INSERT INTO session_v2 VALUES ('old',?,0,NULL,NULL)", (str(repo),))
                    db.commit()
                else:
                    root = home / ".gemini/antigravity-cli"
                    old = root / "brain/old/.system_generated/logs/transcript_full.jsonl"
                    fixture.write(old, {"created_at": "2020-01-01T00:00:00Z"})
                    db = sqlite3.connect(root / "conversation_summaries.db")
                    self.addCleanup(db.close)
                    db.execute("CREATE TABLE conversation_summaries(conversation_id,workspace_uris,parent_conversation_id)")
                    db.execute("INSERT INTO conversation_summaries VALUES ('old',?,NULL)", (json.dumps([repo.as_uri()]),))
                    db.commit()
                fixture.collect("enable")
                for key, cwd in (("new", repo), ("separate", other)):
                    fixture.write(fixture.codex.with_name(key + ".jsonl"),
                                  {"type": "session_meta", "payload": {"id": key, "cwd": str(cwd)}},
                                  {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                                       "content": key}})
                if provider == "opencode":
                    db.execute("INSERT INTO session_message VALUES('turn','old','user',?,?)",
                               (time.time()*1000, '{"text":"old secret"}'))
                    db.commit()
                else:
                    fixture.write(old, {"content": "old secret"})
                for cwd in (repo, other):
                    (cwd / "docs/plans").mkdir(parents=True)
                    (cwd / "docs/plans/auto.md").write_text("outside" if cwd == other else "unattributed")
                (repo / "docs/plans/mine.md").write_text("---\nsession_id: new\n---\nconfirmed")
                fixture.collect("once")
                self.assertCountEqual([e[2].splitlines()[-1] for e in fixture.events()],
                                      ["new", "separate", "outside", "confirmed"])
                fixture.write(fixture.codex.with_name("later.jsonl"),
                              {"type": "session_meta", "payload": {"id": "later", "cwd": str(repo)}})
                (repo / "docs/plans/later.md").write_text("no overlap")
                self.assertEqual(fixture.collect("once")["added"], 1)
                self.assertIn("no overlap", [e[2] for e in fixture.events()])

    def test_broken_material_config_at_enable_keeps_conversations_and_retries(self):
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text("{")
        self.assertTrue(self.collect("enable")["enabled"])
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "next"}})
        self.assertEqual(self.collect("once", code=1)["added"], 1)
        self.assertEqual([e[2] for e in self.events()], ["next"])
        self.assertTrue(self.collect("status")["errors"])
        config.write_text("[]")
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertFalse(self.collect("status")["errors"])

    def test_broken_config_never_blocks_registration_of_a_new_conversation(self):
        self.collect("enable")
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text("{")
        folder = self.home / "elsewhere"
        folder.mkdir()
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(folder)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "next"}})
        self.assertEqual(self.collect("once", code=1)["added"], 1)
        self.assertEqual([e[2] for e in self.events()], ["next"])
        self.write(self.codex, {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                                     "content": "again"}})
        self.assertEqual(self.collect("once", code=1)["added"], 1)
        config.write_text(json.dumps([{"cwd": "~no-such-person-fixture/work", "path": "~/notes"}]))
        self.assertGreater(self.collect("once", code=1)["failed"], 0)
        config.write_text("[]")
        self.assertEqual(self.collect("once")["failed"], 0)
        self.assertFalse(self.collect("status")["errors"])

    def test_running_watch_pauses_only_materials_and_recovers_new_documents(self):
        self.collect("enable")
        process = subprocess.Popen([sys.executable, BIN / "memory-collector", "watch", "--interval", "1"],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        with ThreadPoolExecutor(1) as pool:
            def tick():
                return json.loads(pool.submit(process.stdout.readline).result(15))
            try:
                self.assertEqual(tick()["added"], 0)
                self.assertEqual(self.collect("pause-materials")["materials"], "paused")
                self.assertEqual(self.collect("status")["materials"], "paused")
                self.write(self.codex, {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(self.repo)}},
                           {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                                "content": "conversation"}})
                folder = self.repo / "docs/evidence"
                folder.mkdir(parents=True)
                (folder / "new.md").write_text("material")
                self.assertEqual(tick()["materials"], "paused")
                self.assertEqual([e[2] for e in self.events()], ["conversation"])
                self.assertEqual(self.collect("resume-materials")["materials"], "active")
                self.assertEqual(tick()["materials"], "active")
                self.assertCountEqual([e[2] for e in self.events()], ["conversation", "material"])
                self.assertEqual(tick()["added"], 0)
            finally:
                if process.poll() is None:
                    process.terminate()
                process.communicate(timeout=15)

    def watch_once(self):
        process = subprocess.Popen([sys.executable, BIN / "memory-collector", "watch", "--interval", "1"],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
        with ThreadPoolExecutor(1) as pool:
            try:
                return json.loads(pool.submit(process.stdout.readline).result(15))
            finally:
                if process.poll() is None:
                    process.terminate()
                process.communicate(timeout=15)

    def test_watch_restart_retains_the_original_start_and_never_imports_old_tool_results(self):
        root = self.claude.parents[2]
        self.write(root / "conversation.jsonl", {"type": "assistant", "message": {"content": "before"}})
        self.collect("enable")
        self.write(root / "after.jsonl", {"type": "assistant", "message": {"content": "one"}})
        self.assertEqual(self.watch_once()["added"], 1)
        self.write(root / "conversation.jsonl", {"type": "assistant", "message": {"content": "continued"}})
        self.write(root / "after.jsonl", {"type": "assistant", "message": {"content": "two"}})
        result = root / "conversation/tool-results/old.txt"
        result.parent.mkdir(parents=True)
        result.write_text("old tool")
        self.assertEqual(self.watch_once()["added"], 1)
        self.assertCountEqual([e[2] for e in self.events()], ["one", "two"])

    def test_collecting_without_enable_never_imports_current_or_past_sessions(self):
        self.write(self.claude, {"type": "assistant", "message": {"content": "old"}})
        for command in ("once", "watch"):
            result = subprocess.run([sys.executable, BIN / "memory-collector", command], env=self.env,
                                    capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.collect("status"), {"enabled": False})
        self.assertFalse(self.db.exists())

    def test_activation_is_one_time_and_old_threads_and_their_children_never_import(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "parent", "cwd": str(self.repo)}})
        self.write(self.claude.parents[2] / "conversation.jsonl", {"type": "assistant",
                   "message": {"content": "old answer"}})
        kata = self.home / ".local/state/kata/events.jsonl"
        self.write(kata, {"run_id": "old", "status": "running"})
        note = self.home / ".local/state/agent-notes/draft.md"
        note.parent.mkdir()
        note.write_text("old note")
        enabled = self.collect("enable")
        self.assertEqual(self.events(), [])
        self.write(self.codex, {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                                     "content": "old thread continued"}})
        archive = self.home / ".codex/archived_sessions/rollout.jsonl.zst"
        archive.parent.mkdir()
        archive.write_bytes(zstd.compress(self.codex.read_bytes()))
        self.codex.unlink()
        self.write(self.codex.with_name("child.jsonl"),
                   {"type": "session_meta", "payload": {"id": "child", "parent_thread_id": "parent"}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "old child"}})
        self.write(self.codex.with_name("descendant.jsonl"),
                   {"type": "session_meta", "payload": {"source": {"subagent": {"thread_spawn":
                                                                                 {"parent_thread_id": "child"}}}}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                         "content": "grandchild"}})
        self.write(self.claude, {"type": "assistant", "message": {"content": "old child"}})
        self.write(self.claude.parents[2] / "late.jsonl", {"type": "assistant", "timestamp": "2020-01-01T00:00:00Z",
                                                          "message": {"content": "copied history"}})
        self.write(kata, {"run_id": "old", "status": "done"}, {"run_id": "continuation", "session_id": "parent"})
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), [])
        self.write(self.codex.with_name("next.jsonl"), {"type": "session_meta", "payload": {"id": "new"}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "next"}})
        self.write(kata, {"run_id": "new"})
        note.with_name("new.md").write_text("---\nsession_id: new\n---\nnew note")
        self.assertEqual(self.collect("enable")["since"], enabled["since"])
        self.assertEqual(self.collect("once")["added"], 3)
        self.assertCountEqual([e[2].splitlines()[-1] for e in self.events()], ["next", "new note", '{"run_id":"new"}'])
        self.assertEqual(self.collect("status")["pending"], 0)
        self.assertEqual(self.collect("once")["added"], 0)

    def test_reintroduced_old_session_and_old_kata_rows_never_import(self):
        root = self.claude.parents[2]
        self.write(root / "active.jsonl", {"type": "assistant", "sessionId": "actual-id",
                                          "message": {"content": "before"}})
        kata = self.home / ".local/state/kata/checks.jsonl"
        self.write(kata, {"checks": {"old": "previous"}})
        self.collect("enable")
        self.write(root / "side.jsonl", {"type": "assistant", "parentSessionId": "actual-id",
                                        "message": {"content": "old child"}})
        self.write(kata, {"run_id": "new", "session_id": None})
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([json.loads(e[2]) for e in self.events()], [{"run_id": "new", "session_id": None}])

    def test_updates_without_a_new_session_are_excluded(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "old-thread"}})
        state = self.home / ".local/state"
        notes = state / "agent-notes"
        notes.mkdir(parents=True)
        path = notes / "updated.md"
        path.write_text("older")
        self.collect("enable")
        (notes / "old.md").write_text("---\nsession_id: old-thread\n---\ncontinued")
        (notes / "old.json").write_text(json.dumps({"sessionId": "old-thread", "text": "continued"}))
        self.write(state / "kata-research/codex/old-thread.jsonl", {"urls": ["old"]})
        with path.open("a") as file:
            file.write(" then updated")
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), [])

    def test_new_session_does_not_import_a_preexisting_note_after_append(self):
        root = self.repo / "docs/evidence"
        root.mkdir(parents=True)
        old = root / "old.md"
        old.write_text("previous")
        self.collect("enable")
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "new", "cwd": str(self.repo)}})
        self.collect("once")
        with old.open("a") as stream:
            stream.write(" appended")
        (root / "new.md").write_text("new")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([e[2] for e in self.events()], ["new"])
        self.assertEqual(self.collect("status")["pending"], 0)

    def test_replacement_of_existing_paths_is_excluded_across_restarts(self):
        note = self.repo / "docs/evidence/old.md"
        standalone = self.home / ".local/state/agent-notes/old.md"
        custom = self.home / "custom/old.md"
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(self.repo), "path": str(custom)}]))
        for path in (note, standalone, custom):
            path.parent.mkdir(parents=True)
            path.write_text("old")
        since = self.collect("enable")["since"]
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "new", "cwd": str(self.repo)}})
        for path in (note, standalone, custom):
            temp = path.with_name("replacement")
            temp.write_text("---\nsession_id: new\n---\nold plus new")
            temp.replace(path)
        fresh = note.with_name("fresh.md")
        fresh.write_text("fresh")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(self.collect("enable")["since"], since)
        self.assertEqual(self.watch_once()["added"], 0)
        self.assertEqual([event[2] for event in self.events()], ["fresh"])

    def test_retrofit_and_first_workspace_scan_record_old_paths_before_replacement(self):
        outside = self.home / "outside"
        old = self.repo / "docs/evidence/first.md"
        other = outside / "docs/kata/second.md"
        for path in (old, other):
            path.parent.mkdir(parents=True)
            path.write_text("old")
        self.db.parent.mkdir(parents=True)
        since = time.time()
        subprocess.run([sys.executable, BIN / "memory-sqlite", "--project", "demo", "search", "none"],
                       env=self.env, capture_output=True, check=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE collection_start (slot INTEGER PRIMARY KEY NOT NULL, since REAL NOT NULL)")
            db.execute("INSERT INTO collection_start VALUES (1,?)", (since,))
        self.collect("once")
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "active", "cwd": str(outside)}})
        self.collect("once")
        self.write(self.codex.with_name("second.jsonl"),
                   {"type": "session_meta", "payload": {"id": "second", "cwd": str(self.repo)}})
        for path in (old, other):
            temp = path.with_name("temp")
            temp.write_text("old appended")
            temp.replace(path)
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.collect("status")["since"], since)

    def test_first_scan_of_unregistered_workspace_excludes_every_existing_material(self):
        elsewhere = self.home / "outside"
        folder = elsewhere / "docs/evidence"
        folder.mkdir(parents=True)
        old = folder / "old.md"
        old.write_text("prior")
        self.collect("enable")
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(elsewhere)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "next"}})
        temporary = folder / "replacement"
        temporary.write_text("prior with edits")
        temporary.replace(old)
        (folder / "unproven.md").write_text("first seen")
        self.assertEqual(self.collect("once")["added"], 1)
        (folder / "new.md").write_text("after observation")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertCountEqual([e[2] for e in self.events()], ["next", "after observation"])

    def test_session_start_registers_unseen_workspace_once_before_new_notes(self):
        elsewhere = self.home / "outside"
        folder = elsewhere / "docs/evidence"
        folder.mkdir(parents=True)
        old = folder / "prior.md"
        old.write_text("prior")
        def start():
            subprocess.run([sys.executable, "-B", "-c",
                            "import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                            "from memory_collect import snapshot_workspace; snapshot_workspace(Path(sys.argv[2]))",
                            BIN, elsewhere], check=True, env=self.env)
        start()
        self.assertFalse(self.db.exists())
        self.collect("enable")
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(elsewhere)}})
        start()
        (folder / "replacement").write_text("prior edited")
        (folder / "replacement").replace(old)
        (folder / "new.md").write_text("new")
        start()
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([e[2] for e in self.events()], ["new"])

    def test_retrofit_excludes_files_replaced_before_first_scan_without_resetting_the_start(self):
        folder = self.repo / "docs/evidence"
        folder.mkdir(parents=True)
        old = folder / "old.md"
        old.write_text("prior")
        since = time.time()
        subprocess.run([sys.executable, BIN / "memory-sqlite", "--project", "demo", "search", "none"],
                       env=self.env, capture_output=True, check=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE collection_start (slot INTEGER PRIMARY KEY NOT NULL, since REAL NOT NULL)")
            db.execute("INSERT INTO collection_start VALUES (1,?)", (since,))
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "next", "cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "next"}})
        (folder / "temp").write_text("prior with edits")
        (folder / "temp").replace(old)
        self.collect("once")
        self.assertEqual([e[2] for e in self.events()], ["next"])
        self.assertEqual(self.collect("status")["since"], since)


class Collector(Fixture):
    def setUp(self):
        super().setUp()
        self.collect("enable")

    def test_new_session_never_collects_unrelated_or_earlier_materials(self):
        other = self.repo.parent / "other"
        subprocess.run(["git", "init", "-q", other], env=self.env, check=True)
        for repo in (self.repo, other):
            stage = repo / "notes/stage-4"
            stage.mkdir(parents=True)
            (stage / "spec.md").write_text("previous")
            (stage / "acceptance.md").write_text("previous")
        self.collect("once")
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "one", "cwd": str(self.repo)}})
        self.collect("once")
        (other / "notes/stage-4/spec.md").write_text("unrelated")
        (self.repo / "notes/stage-4/spec.md").write_text("old file edited")
        (self.repo / "notes/stage-4/fresh.md").write_text("fresh")
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(other), "path": str(other / "notes/stage-4/spec.md")}]))
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([e[2] for e in self.events()], ["fresh"])

    def test_records_new_parent_and_child_sessions(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "root", "cwd": str(self.repo)}})
        self.write(self.codex.with_name("child.jsonl"),
                   {"type": "session_meta", "payload": {"id": "child", "parent_thread_id": "root"}})
        self.write(self.claude.parents[2] / "conversation.jsonl",
                   {"type": "assistant", "sessionId": "conversation", "message": {"content": "parent"}})
        self.write(self.claude, {"type": "assistant", "sessionId": "conversation",
                                 "agentId": "child-agent", "message": {"content": "child"}})
        self.collect("once")
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        self.assertCountEqual(db.execute("SELECT child_id,parent_id FROM session_parents").fetchall(),
                              [("child", "root"), ("child-agent", "conversation")])

    def test_automatically_collects_sessions_child_tools_and_notes_in_separate_projects(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "依頼"}},
                   {"type": "response_item", "payload": {"type": "reasoning", "content": "非公開"}},
                   {"type": "response_item", "payload": {"type": "function_call", "name": "demo"}},
                   {"type": "response_item", "payload": {"type": "function_call_output", "output": "結果"}})
        self.write(self.claude, {"type": "session-owner", "sessionId": "private"},
                   {"type": "assistant", "cwd": str(self.home), "isSidechain": True,
                    "message": {"content": [{"type": "thinking", "thinking": "非公開"},
                                            {"type": "text", "text": "子の回答"}]}},
                   {"type": "user", "message": {"content": "token=" + "example" * 3}})
        note = self.repo / "docs/kata/decision.tsv"
        note.parent.mkdir(parents=True)
        note.write_text("選択理由", encoding="utf-8")
        self.assertEqual(self.events(), [])
        self.assertEqual(self.collect("once")["added"], 5)
        events = {body: (project, kind) for project, kind, body in self.events()}
        self.assertEqual(len(events), 5)
        for project, _ in events.values():
            self.assertRegex(project, r"^[0-9a-f]{64}$")
        self.assertEqual(events["依頼"][0], events["選択理由"][0])
        self.assertNotEqual(events["依頼"][0], events["子の回答"][0])
        self.assertEqual(events["子の回答"][1], "assistant")
        self.assertEqual({json.loads(k)["type"] for k, v in events.items() if v[1] == "tool"},
                         {"function_call", "function_call_output"})
        self.assertEqual(self.collect("status")["skipped"], 1)
        self.assertEqual(self.collect("once")["added"], 0)
        note.write_text("変更理由", encoding="utf-8")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(len(self.events()), 6)

    def test_archive_and_append_preserve_event_identity(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "前"}})
        self.assertEqual(self.collect("once")["added"], 1)
        self.write(self.codex, {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                                     "content": "後"}})
        self.assertEqual(self.collect("status").get("pending"), 1)
        result = self.collect("once")
        self.assertEqual((result["added"], result["accepted"]), (1, 1))
        self.assertEqual(self.collect("status")["pending"], 0)
        self.assertEqual(self.collect("status")["accepted"], 2)
        archive = self.home / ".codex/archived_sessions/rollout.jsonl.zst"
        archive.parent.mkdir()
        archive.write_bytes(zstd.compress(self.codex.read_bytes()))
        self.codex.unlink()
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual([e[2] for e in self.events()], ["前", "後"])

    def test_invalid_tail_retries_after_writer_finishes(self):
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "先頭"}})
        with self.claude.open("a") as f:
            f.write('{"type":"user","message":{"content":"tail"')
        self.assertEqual(self.collect("once", code=1)["failed"], 1)
        self.assertEqual(self.collect("status")["failed"], 1)
        with self.claude.open("a") as f:
            f.write("}}\n")
        self.assertEqual(self.collect("once")["failed"], 0)
        self.assertCountEqual([e[2] for e in self.events()], ["tail", "先頭"])
        self.assertEqual(self.collect("status")["failed"], 0)

    def test_slug_uses_adopted_memory_when_checkout_is_gone(self):
        old = self.home / "old"
        def run(*args, **kwargs):
            return subprocess.run(args, env=self.env, check=True, capture_output=True, encoding="utf-8", **kwargs).stdout
        run("git", "init", "-q", "-b", "main", old)
        (old / "MEMORY.md").write_text("index")
        run("git", "-C", old, "add", "MEMORY.md")
        run("git", "-C", old, "-c", "user.name=Example", "-c", "user.email=sample@example.org",
            "commit", "--no-gpg-sign", "-qm", "test: index")
        run(sys.executable, BIN / "memory-sqlite", "adopt", old)
        old.rename(self.home / "retired")
        run("git", "init", "-q", self.repo)
        run("git", "-C", self.repo, "config", "agentMemory.projectId", "demo")
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "jasmine"}})
        self.collect("once")
        slug = run(shutil.which("bash"), BIN.parent / "hooks/inject-memory.sh", self.env["AGENT_MEMORY_DIR"], "slug",
                   input=json.dumps({"cwd": str(self.repo)})).strip()
        self.assertTrue(slug.startswith("repo-"))
        self.assertEqual(self.events(), [(slug, "assistant", "jasmine")])

    def test_excludes_linked_and_private_material_and_preserves_tool_results(self):
        project = self.claude.parents[2]
        self.write(project / "conversation.jsonl",
                   {"type": "assistant", "cwd": str(self.repo), "message": {"content": "結果を参照"}})
        results = project / "conversation/tool-results"
        results.mkdir(parents=True)
        (results / "result.txt").write_text("長い出力")
        (results / "image.png").write_bytes(b"ignored")
        elsewhere = self.home / "other"
        elsewhere.mkdir()
        (elsewhere / "private.md").write_text("非公開")
        (self.repo / "docs").symlink_to(elsewhere, target_is_directory=True)
        (elsewhere / "kata").mkdir()
        (elsewhere / "kata/note.md").write_text("他の作業")
        self.collect("once")
        self.assertCountEqual([(kind, body) for _,kind,body in self.events()],
                              [("assistant", "結果を参照"), ("tool", "長い出力")])
        self.assertEqual(self.collect("status").get("excluded"), 1)

    def test_tool_arguments_do_not_hide_sensitive_values_behind_json_encoding(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "function_call", "name": "demo",
                    "arguments": json.dumps({"token": "x" * 12})}})
        self.assertEqual(self.collect("once")["skipped"], 1)
        self.assertEqual(self.events(), [])

    def test_changed_prefix_still_checks_conflicts_when_a_transcript_grows(self):
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "first"}})
        self.collect("once")
        self.claude.write_bytes(self.claude.read_bytes().replace(b"first", b"other"))
        self.write(self.claude, {"type": "assistant", "message": {"content": "more"}})
        self.assertEqual(self.collect("once", code=1)["failed"], 1)
        self.assertEqual([event[2] for event in self.events()], ["first"])

    def test_appended_worker_input_keeps_its_original_role(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo), "thread_source": "subagent"}})
        self.collect("once")
        self.write(self.codex, {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                                     "content": "task"}})
        self.collect("once")
        self.assertEqual(self.events()[0][1], "unknown")

    def test_only_explicit_project_materials_and_configured_files_are_collected(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        self.collect("once")
        for name in ["docs/evidence/verification.tsv", ".agents/plans/design.md", "notes/stage-1/spec.md",
                     "notes/stage-1/acceptance.md", "notes/stage-1/evidence/verified.txt", "notes/plan.md",
                     "notes/stage-1/review/changes.diff", "docs/other.md", "notes/other/data.md",
                     "notes/stage-1/evidence/profile/cookies.sqlite"]:
            file = self.repo / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(name)
        extra = self.home / "custom/summary.md"
        extra.parent.mkdir()
        extra.write_text("summary")
        (extra.parent / "unrelated.txt").write_text("unrelated")
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(self.repo), "path": "~/custom/summary.md"}]))
        self.assertEqual(self.collect("status")["pending"], 8)
        self.assertEqual(self.collect("once")["added"], 8)
        self.assertCountEqual([e[2] for e in self.events()], [
            "docs/evidence/verification.tsv", ".agents/plans/design.md", "notes/stage-1/spec.md",
            "notes/stage-1/acceptance.md", "notes/stage-1/evidence/verified.txt", "notes/plan.md",
            "notes/stage-1/review/changes.diff", "summary"])
        self.assertEqual(len({e[0] for e in self.events()}), 1)
        self.assertEqual(self.collect("status")["pending"], 0)
        self.assertEqual(self.collect("once")["added"], 0)

    @unittest.skipUnless(os.name == "nt", "Windows の bash の選び方を確かめる")
    def test_collects_from_checkout_when_another_bash_precedes_git_bash(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True, env=self.env)
        other = self.home / "other"
        other.mkdir()
        shutil.copy(Path(os.environ["SystemRoot"], "System32/whoami.exe"), other / "bash.exe")
        self.env["PATH"] = f"{other}{os.pathsep}{self.env['PATH']}"
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "依頼"}})
        self.assertEqual(self.collect("once")["added"], 1)

    def test_collects_tool_output_cut_in_the_middle_of_a_character(self):
        project = self.claude.parents[2]
        self.write(project / "conversation.jsonl",
                   {"type": "assistant", "cwd": str(self.repo), "message": {"content": "結果を参照"}})
        time.sleep(0.05)
        result = project / "conversation/tool-results/output.txt"
        result.parent.mkdir(parents=True)
        result.write_bytes("途中で切れた出力".encode()[:-1])
        self.assertEqual(self.collect("once")["failed"], 0)
        self.assertTrue(any("途中で切れた出" in str(event) for event in self.events()))

    def test_unchanged_material_does_not_require_a_live_project_lookup(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True, env=self.env)
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        artifact = self.repo / "docs/kata/evidence.txt"
        artifact.parent.mkdir(parents=True)
        artifact.write_text("evidence")
        self.assertEqual(self.collect("once")["added"], 1)
        (self.db.parent / "personal.active").touch()
        self.assertEqual(self.collect("status")["failed"], 0)
        self.assertEqual(self.collect("once")["unchanged"], 2)
        artifact.write_text("evidence updated")
        self.assertEqual(self.collect("once", code=1)["failed"], 1)

    def test_kata_checks_and_events_stay_out_of_recall(self):
        state = self.home / ".local/state/kata"
        for name in ("checks", "events"):
            self.write(state / f"{name}.jsonl", {"run_id": "example", "checks": {"smoke": {"status": "pass"}},
                                                 "thinking": "private"})
        self.assertEqual(self.collect("once")["added"], 2)
        self.write(state / "checks.jsonl", {"run_id": "example", "acceptance": "pass"})
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual({(p, k) for p, k, _ in self.events()}, {("kata", "unknown")})
        self.assertNotIn("thinking", str(self.events()))
        output = subprocess.check_output([sys.executable, BIN / "memory-sqlite", "--project",
                                          "kata", "search", "smoke"], env=self.env)
        self.assertEqual(json.loads(output), [])

    def test_kata_sync_preserves_distinct_runs_at_the_same_log_position(self):
        other = Fixture()
        other.setUp()
        self.addCleanup(other.doCleanups)
        other.collect("enable")
        sync = [sys.executable, BIN / "memory-sqlite", "--project", "kata", "sync", self.home / "exchange"]
        for fixture, run in ((self, "first"), (other, "second")):
            fixture.write(fixture.home / ".local/state/kata/events.jsonl", {"run_id": run})
            self.assertEqual(fixture.collect("once")["added"], 1)
            result = subprocess.run(sync, env=fixture.env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        subprocess.run(sync, env=self.env, capture_output=True, check=True)
        for fixture in (self, other):
            self.assertCountEqual([json.loads(body)["run_id"] for _, _, body in fixture.events()],
                                  ["first", "second"])

    def test_agent_notes_are_matched_by_explicit_working_directory(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "question"}})
        path = self.home / ".local/state/agent-notes"
        path.mkdir(parents=True)
        (path / "task.md").write_text(f"---\ncwd: {self.repo}\n---\nresult")
        (path / "other.md").write_text("other")
        self.collect("once")
        projects = {body.splitlines()[-1]: project for project, _, body in self.events()}
        self.assertEqual(projects["result"], projects["question"])
        self.assertNotIn("other", projects)

    def test_binary_log_is_excluded_and_broken_diff_byte_remains_visible(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        folder = self.repo / "docs/evidence"
        folder.mkdir(parents=True)
        (folder / "binary.log").write_bytes(b"\xff\0abcd")
        (folder / "review.diff").write_bytes(b"change\xff\n")
        self.assertEqual(self.collect("once")["excluded"], 1)
        self.assertEqual(self.collect("status")["excluded"], 1)
        self.assertEqual([e[2] for e in self.events()], ["change\\xff\n"])

    def test_binary_material_does_not_interrupt_text_collection(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        folder = self.repo / "docs/kata"
        folder.mkdir(parents=True)
        (folder / "module.pyc").write_bytes(b"\xff\x00\xfe")
        (folder / "result.md").write_text("result")
        self.assertEqual(self.collect("once")["failed"], 0)
        self.assertEqual(self.collect("status")["failed"], 0)
        self.assertEqual([e[2] for e in self.events()], ["result"])
        self.assertEqual(self.collect("once")["added"], 0)


if __name__ == "__main__":
    unittest.main()
