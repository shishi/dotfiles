from compression import zstd
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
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


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/hooks/lib"))
from git_bash import bash

BIN = Path(__file__).resolve().parents[1] / "agent-shared/bin"
sys.path.insert(0, str(BIN))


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
            def tick(*, added=0):
                deadline = time.monotonic() + 15
                while (remaining := deadline - time.monotonic()) > 0:
                    result = json.loads(pool.submit(process.stdout.readline).result(remaining))
                    if not added or result["added"]:
                        self.assertEqual(result["added"], added)
                        return result
                self.fail("作業履歴の収集結果が届きませんでした。")
            try:
                tick()
                self.assertEqual(self.collect("pause-materials")["materials"], "paused")
                self.assertEqual(self.collect("status")["materials"], "paused")
                self.write(self.codex, {"type": "session_meta", "payload": {"id": "fresh", "cwd": str(self.repo)}},
                           {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                                "content": "conversation"}})
                folder = self.repo / "docs/evidence"
                folder.mkdir(parents=True)
                (folder / "new.md").write_text("material")
                self.assertEqual(tick(added=1)["materials"], "paused")
                self.assertEqual([e[2] for e in self.events()], ["conversation"])
                self.assertEqual(self.collect("resume-materials")["materials"], "active")
                self.assertEqual(tick(added=1)["materials"], "active")
                self.assertCountEqual([e[2] for e in self.events()], ["conversation", "material"])
                tick()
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

    def test_collection_packs_new_bodies(self):
        import memory_store as store
        import memory_pack
        with closing(store.connect(self.db)) as db:
            with db:
                for i in range(memory_pack.BATCH):
                    store.put(db, dict(id=f"item-{i}", project="demo", kind="tool", source="test",
                                       time="", key="", parents=[], body=f"保存の確認 {i}"))
        self.assertEqual(self.collect("once")["failed"], 0)
        with closing(store.connect(self.db)) as db:
            self.assertGreater(db.execute("SELECT count(*) FROM dictionary_uses WHERE dictionary<0").fetchone()[0], 0)
            self.assertEqual([r["body"] for r in store.records(db, "demo")],
                             [f"保存の確認 {i}" for i in range(memory_pack.BATCH)])
            self.assertTrue(store.search(db, "demo", "保存の確認 100", 1, include_all=True))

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
        self.assertEqual(self.collect("once")["added"], 4)
        events = {body: (project, kind) for project, kind, body in self.events()}
        self.assertEqual(len(events), 4)
        for project, _ in events.values():
            self.assertRegex(project, r"^[0-9a-f]{64}$")
        self.assertEqual(events["依頼"][0], events["選択理由"][0])
        self.assertNotEqual(events["依頼"][0], events["子の回答"][0])
        self.assertEqual(events["子の回答"][1], "assistant")
        self.assertEqual({op["type"] for k, v in events.items() if v[1] == "tool"
                          for op in json.loads(k)["operations"]},
                         {"function_call", "function_call_output"})
        self.assertEqual(self.collect("status")["skipped"], 1)
        self.assertEqual(self.collect("once")["added"], 0)
        note.write_text("変更理由", encoding="utf-8")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(len(self.events()), 5)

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

    def select_project(self, name):
        subprocess.run(["git", "-C", self.repo, "config", "agentMemory.projectId", name],
                       env=self.env, check=True)

    def test_manually_imported_transcripts_do_not_choose_the_automatic_project(self):
        from hashlib import sha256
        project = sha256(os.fsencode(self.repo)).hexdigest()
        log = self.claude.parents[2] / "demo.jsonl"
        self.write(log, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "jasmine"}})
        sql = [sys.executable, BIN / "memory-sqlite", "--project"]
        subprocess.run([*sql, "archive", "ingest", "claude", "claude/demo.jsonl", log],
                       env=self.env, check=True, capture_output=True)
        self.assertEqual(self.collect("once")["added"], 1)
        for target in ("archive", project):
            result = subprocess.check_output([*sql, target, "search", "jasmine"], env=self.env)
            self.assertEqual([r["body"] for r in json.loads(result)], ["jasmine"])

    def test_unchanged_material_stays_in_its_project_when_a_directory_is_reused(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("first")
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        self.collect("once")
        custom = self.home / "custom/summary.md"
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(self.repo), "path": str(custom)}]))
        files = [custom, self.repo / "docs/evidence/summary.md"]
        for file in files:
            file.parent.mkdir(parents=True)
            file.write_text("old")
        self.assertEqual(self.collect("once")["added"], 2)
        saved = self.events()
        self.select_project("second")
        for file in files:
            file.touch()
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), saved)
        for file in files:
            replacement = file.with_suffix(".new")
            replacement.write_bytes(file.read_bytes())
            replacement.replace(file)
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), saved)
        for file in files:
            file.write_text("changed")
        self.assertEqual(self.collect("once")["added"], 2)
        self.assertCountEqual([text for project, _, text in self.events() if project != saved[0][0]],
                              ["changed", "changed"])

    def use_legacy_layout(self, db, *, custom=False):
        db.executescript("""
            DROP TABLE collected_items;
            DROP TABLE session_roots;
            DELETE FROM collected_files WHERE source GLOB 'material/*';
            CREATE TABLE session_workspaces(id TEXT PRIMARY KEY, cwd TEXT NOT NULL);
            CREATE TABLE session_sources(source TEXT PRIMARY KEY, session_id TEXT NOT NULL);
        """)
        for (key,) in db.execute("SELECT id FROM sessions"):
            cwd = self.repo.parent / "other" if key == "other" else self.repo
            db.execute("INSERT INTO session_workspaces VALUES (?,?)", (key, str(cwd)))
        for (source,) in db.execute("""
            SELECT source FROM transcript_offsets UNION SELECT source FROM collection_errors
        """):
            db.execute("INSERT INTO session_sources VALUES (?,?)", (source, Path(source).stem))
        for index, (project, source) in enumerate(db.execute("""
            SELECT project,source FROM events WHERE kind='note' ORDER BY sequence
        """).fetchall()):
            old = f"work/{project}/docs/evidence/summary.md"
            if custom and index == 1:
                label = sha256(os.fsencode(self.repo) + b"\0" + os.fsencode(self.home / "custom.md")).hexdigest()
                old = f"custom/{label}/custom.md"
            db.execute("UPDATE events SET source=? WHERE source=?", (old, source))
            db.execute("INSERT OR IGNORE INTO collected_files VALUES (?,?,1,0)", (old, "old"))

    def test_upgrade_does_not_claim_a_manual_import_when_the_collector_failed(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("current")
        log = self.claude.parents[2] / "demo.jsonl"
        self.write(log, *({"type": "assistant", "cwd": str(self.repo), "message": {"content": f"jasmine {i}"}}
                          for i in range(256)))
        subprocess.run([sys.executable, BIN / "memory-sqlite", "--project", "archive", "ingest", "claude",
                        "claude/demo.jsonl", log], check=True, env=self.env, capture_output=True)
        complete = log.read_bytes()
        log.write_bytes(complete.splitlines()[0] + b'\n{"type":')
        self.assertEqual(self.collect("once", code=1)["added"], 0)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        log.write_bytes(complete)
        self.assertEqual(self.collect("once")["added"], 256)
        self.assertEqual(len(self.events()), 512)
        self.assertEqual(self.collect("once")["added"], 0)

    def test_upgrade_keeps_a_short_import_under_another_repository_id_separate(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("archive")
        hook = BIN.parent / "hooks/inject-memory.sh"
        archive = subprocess.check_output([bash(), hook, "slug"], cwd=self.repo, env=self.env,
                                          stdin=subprocess.DEVNULL, encoding="utf-8").strip()
        self.select_project("current")
        log = self.claude.parents[2] / "demo.jsonl"
        self.write(log, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "jasmine"}})
        subprocess.run([sys.executable, BIN / "memory-sqlite", "--project", archive, "ingest", "claude",
                        "claude/demo.jsonl", log], check=True, env=self.env, capture_output=True)
        complete = log.read_bytes()
        log.write_bytes(complete + b'{"type":')
        self.assertEqual(self.collect("once", code=1)["added"], 0)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        log.write_bytes(complete)
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([text for key, _, text in self.events() if key != archive], ["jasmine"])

    def register_opencode_sessions(self, *roots):
        path = self.home / ".local/share/opencode/opencode.db"
        path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE session_v2(id,directory,time_created,parent_id,fork_session_id);
                CREATE TABLE session_message(id,session_id,type,time_created,data);
                CREATE TABLE session_part(message_id,session_id,ordinal,type,time_created,data);
            """)
            for root in roots:
                db.execute("INSERT INTO session_v2 VALUES (?,?,?,NULL,NULL)",
                           (root.name, str(root), int(time.time() * 1000) + 1))

    def test_upgrade_keeps_a_moved_folder_and_a_recreated_copy_in_the_previous_project(self):
        self.check_workspace_copy(upgrade=True)

    def test_collection_distinguishes_copies_in_separate_workspaces(self):
        self.check_workspace_copy(upgrade=False)

    def check_workspace_copy(self, *, upgrade):
        other = self.repo.parent / "other"
        for root in (self.repo, other):
            subprocess.run(["git", "init", "-q", root], env=self.env, check=True)
            subprocess.run(["git", "-C", root, "config", "agentMemory.projectId", "shared"],
                           env=self.env, check=True)
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        self.register_opencode_sessions(other)
        self.collect("once")
        original = (self.repo if upgrade else other) / "docs/evidence/summary.md"
        original.parent.mkdir(parents=True)
        original.write_text("shared template")
        self.assertEqual(self.collect("once")["added"], 1)
        saved = self.events()
        if upgrade:
            with closing(sqlite3.connect(self.db)) as db, db:
                self.use_legacy_layout(db)
            moved = other / original.relative_to(self.repo)
            moved.parent.parent.mkdir()
            original.parent.rename(moved.parent)
            original = moved
        self.select_project("separate")
        copy = self.repo / "docs/evidence/summary.md"
        copy.parent.mkdir(parents=True)
        shutil.copyfile(original, copy)
        if upgrade:
            self.assertEqual(self.collect("once")["added"], 0)
            self.assertEqual(self.events(), saved)
        else:
            self.assertEqual(self.collect("once")["added"], 1)
            self.assertEqual(len({key for key, _, text in self.events() if text == "shared template"}), 2)
        self.assertEqual(self.collect("once")["added"], 0)

    def test_upgrade_locates_materials_without_a_transcript_offset(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("first")
        other = self.repo.parent / "other"
        other.mkdir()
        self.register_opencode_sessions(self.repo, other)
        self.collect("once")
        note = self.repo / "docs/evidence/summary.md"
        unrelated = other / "docs/evidence/summary.md"
        for file, text in ((note, "workshop"), (unrelated, "different")):
            file.parent.mkdir(parents=True)
            file.write_text(text)
        self.assertEqual(self.collect("once")["added"], 2)
        saved = self.events()
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        self.select_project("second")
        replacement = note.with_suffix(".new")
        replacement.write_bytes(note.read_bytes())
        replacement.replace(note)
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), saved)
        note.write_text("changed")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertCountEqual([text for _, _, text in self.events()], ["workshop", "different", "changed"])

    def test_upgrade_keeps_history_available_when_personal_memory_is_unreadable(self):
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "old"}})
        self.assertEqual(self.collect("once")["added"], 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        subprocess.run([sys.executable, BIN / "memory-sqlite", "init"], env=self.env, check=True,
                       capture_output=True)
        personal = self.db.with_name("personal.sqlite3")
        personal.write_bytes(b"unreadable database")
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "next"}})
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertCountEqual([text for _, _, text in self.events()], ["old", "next"])
        self.assertEqual(personal.read_bytes(), b"unreadable database")

    def test_upgrade_keeps_a_replaced_directory_in_its_original_project(self):
        self.check_replaced_directory(shared=False)

    def test_upgrade_keeps_a_replaced_directory_with_multiple_workspaces(self):
        self.check_replaced_directory(shared=True)

    def check_replaced_directory(self, *, shared):
        other = self.repo.parent / "other"
        other.mkdir()
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("first")
        if shared:
            (other / "docs/evidence").mkdir(parents=True)
            subprocess.run(["git", "init", "-q", other], env=self.env, check=True)
            subprocess.run(["git", "-C", other, "config", "agentMemory.projectId", "first"],
                           env=self.env, check=True)
        for repo in (self.repo, other):
            self.write(self.codex.with_name(repo.name + ".jsonl"),
                       {"type": "session_meta", "payload": {"cwd": str(repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/summary.md"
        note.parent.mkdir(parents=True)
        note.write_text("previous")
        self.assertEqual(self.collect("once")["added"], 1)
        saved = self.events()
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        self.select_project("second")
        note.parent.rename(note.parent.with_name("previous"))
        note.parent.mkdir()
        note.write_text("previous")
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), saved)
        note.write_text("new version")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([text for key, _, text in self.events() if key != saved[0][0]], ["new version"])

    def test_upgrade_keeps_an_ambiguous_copy_in_its_project_until_explicit_import(self):
        other = self.repo.parent / "other"
        for repo in (self.repo, other):
            subprocess.run(["git", "init", "-q", repo], env=self.env, check=True)
            subprocess.run(["git", "-C", repo, "config", "agentMemory.projectId", "same"],
                           env=self.env, check=True)
            self.write(self.codex.with_name(repo.name + ".jsonl"),
                       {"type": "session_meta", "payload": {"cwd": str(repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/summary.md"
        note.parent.mkdir(parents=True)
        note.write_text("shared template")
        self.assertEqual(self.collect("once")["added"], 1)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        subprocess.run(["git", "-C", other, "config", "agentMemory.projectId", "different"],
                       env=self.env, check=True)
        new = other / "docs/evidence/summary.md"
        new.parent.mkdir(parents=True)
        new.write_bytes(note.read_bytes())
        note.unlink()
        saved = self.events()
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(self.events(), saved)
        project = subprocess.check_output([bash(), BIN.parent / "hooks/inject-memory.sh", "slug"],
                                          cwd=other, env=self.env, stdin=subprocess.DEVNULL, encoding="utf-8").strip()
        result = subprocess.check_output([sys.executable, BIN / "memory-sqlite", "--project", project,
                                          "ingest", "note", "template", new], env=self.env)
        self.assertEqual(json.loads(result)["added"], 1)
        self.assertEqual(len({key for key, _, text in self.events() if text == "shared template"}), 2)
        self.assertEqual(self.collect("once")["added"], 0)

    def test_upgrade_after_interruption_can_resume_or_reread_the_prefix(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("first")
        rows = [{"type": "assistant", "cwd": str(self.repo), "message": {"content": f"old {i}"}}
                for i in range(256)]
        self.write(self.claude, *rows[:128])
        self.assertEqual(self.collect("once")["added"], 128)
        original = self.claude.read_text(encoding="utf-8")
        self.claude.write_text(original.replace('{"type":', '{ "type":'), encoding="utf-8")
        self.write(self.claude, *rows[128:])
        with self.claude.open("a", encoding="utf-8") as stream:
            stream.write('{"type":"assistant","message":{"content":"new')
        self.assertEqual(self.collect("once", code=1)["failed"], 1)
        saved = self.events()
        self.assertEqual(len(saved), 256)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db)
        self.select_project("second")
        with self.claude.open("a", encoding="utf-8") as stream:
            stream.write('"}}\n')
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([text for key, _, text in self.events() if key != saved[0][0]], ["new"])
        self.assertEqual(self.collect("once")["added"], 0)

    def test_upgrade_keeps_manual_material_versions_separate(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("current")
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        self.collect("once")
        custom = self.home / "custom.md"
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(self.repo), "path": str(custom)}]))
        files = [custom, self.repo / "docs/evidence/summary.md"]
        for file in files:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("old")
        self.assertEqual(self.collect("once")["added"], 2)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.use_legacy_layout(db, custom=True)
            sources = list(db.execute("SELECT source FROM events WHERE kind='note' ORDER BY source"))
        for file, (source,) in zip(files, sources, strict=True):
            file.write_text("updated")
            subprocess.run([sys.executable, BIN / "memory-sqlite", "--project", "archive", "ingest", "note",
                            source, file], check=True, env=self.env, capture_output=True)
        self.assertEqual(self.collect("once")["added"], 2)
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertCountEqual([text for p, _, text in self.events() if p != "archive"],
                              ["old", "old", "updated", "updated"])

    def test_retry_after_a_partial_save_does_not_copy_the_committed_messages(self):
        self.retry_partial_save(upgrade=False)

    def test_upgrade_after_a_partial_save_recovers_the_committed_messages(self):
        self.retry_partial_save(upgrade=True)

    def retry_partial_save(self, *, upgrade):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("first")
        self.write(self.claude, *({"type": "assistant", "cwd": str(self.repo), "message": {"content": f"old {i}"}}
                                   for i in range(256)))
        with self.claude.open("a") as stream:
            stream.write('{"type":"user","message":{"content":"new')
        self.assertEqual(self.collect("once", code=1)["failed"], 1)
        saved = self.events()
        self.assertEqual(len(saved), 256)
        if upgrade:
            with closing(sqlite3.connect(self.db)) as db, db:
                self.use_legacy_layout(db)
        self.select_project("second")
        with self.claude.open("a") as stream:
            stream.write('"}}\n')
        self.assertEqual(self.collect("once")["added"], 1)
        current = [event for event in self.events() if event[0] != saved[0][0]]
        self.assertEqual([text for _, _, text in current], ["new"])
        self.assertCountEqual(self.events(), saved + current)
        self.assertEqual(self.collect("once")["added"], 0)

    def test_a_new_project_cannot_collect_the_previous_lines_at_the_same_path(self):
        from hashlib import sha256
        old = sha256(os.fsencode(self.repo)).hexdigest()
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "jasmine first"}})
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(self.events(), [(old, "assistant", "jasmine first")])
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", "https://github.com/team/other.git"],
                       env=self.env, check=True)
        sql = [sys.executable, BIN / "memory-sqlite"]
        subprocess.run([*sql, "init"], env=self.env, capture_output=True, check=True)
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "jasmine next"}})
        result = self.collect("once")
        self.assertEqual((result["accepted"], result["added"]), (1, 1))
        archive = self.claude.with_suffix(".jsonl.zst")
        archive.write_bytes(zstd.compress(self.claude.read_bytes()))
        self.claude.unlink()
        self.assertEqual(self.collect("once")["added"], 0)
        hook = [bash(), BIN.parent / "hooks/inject-memory.sh"]
        event = json.dumps({"cwd": str(self.repo), "prompt": "jasmine"})
        output = subprocess.check_output([*hook, "lookup"], input=event, env=self.env, encoding="utf-8")
        self.assertNotIn("jasmine next", output)
        self.assertNotIn("jasmine first", output)
        names = subprocess.check_output([*hook, "history-projects"], input=event, env=self.env, encoding="utf-8")
        projects = [arg for name in names.splitlines() for arg in ("--project", name)]
        current = subprocess.check_output([*sql, *projects, "search", "jasmine"], env=self.env)
        self.assertEqual([r["body"] for r in json.loads(current)], ["jasmine next"])
        manual = subprocess.check_output([*sql, "--project", old, "search", "jasmine"], env=self.env)
        self.assertEqual([r["body"] for r in json.loads(manual)], ["jasmine first"])

    def test_opencode_updates_stay_with_the_message_when_the_directory_is_reused(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        self.select_project("previous")
        note = self.home / "imported.md"
        note.write_text("imported")
        subprocess.run([sys.executable, BIN / "memory-sqlite", "--project", "manual", "ingest", "note",
                        "opencode:s:m:1", note], env=self.env, check=True, capture_output=True)
        path = self.home / ".local/share/opencode/opencode.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE session_v2(id,directory,time_created,parent_id,fork_session_id);
                CREATE TABLE session_message(id,session_id,type,time_created,data);
                CREATE TABLE session_part(message_id,session_id,ordinal,type,time_created,data);
                INSERT INTO session_part VALUES ('m','s',1,'text',0,'{"text":"first"}');
            """)
            with db:
                db.execute("INSERT INTO session_v2 VALUES ('s',?,?,NULL,NULL)",
                           (str(self.repo), int(time.time() * 1000) + 1))
            self.assertEqual(self.collect("once")["added"], 1)
            previous, = [key for key, _, text in self.events() if text == "first"]
            self.assertNotEqual(previous, "manual")
            self.select_project("next")
            with db:
                db.execute("UPDATE session_part SET data=?", (json.dumps({"text": "first updated"}),))
                db.execute("INSERT INTO session_part VALUES ('m','s',2,'text',0,?)", (json.dumps({"text": "next"}),))
            self.assertEqual(self.collect("once")["added"], 2)
        self.assertCountEqual([text for project, _, text in self.events() if project == previous],
                              ["first", "first updated"])
        self.assertEqual([text for project, _, text in self.events() if project not in (previous, "manual")], ["next"])

    def test_replaying_a_session_keeps_old_items_in_the_original_project(self):
        root = self.home / ".gemini/antigravity-cli"
        log = root / "brain/demo/.system_generated/logs/transcript_full.jsonl"
        event = dict(created_at="2099-01-01T00:00:00Z", type="USER_INPUT")
        self.write(log, dict(event, step_index=1, content="first"))
        with closing(sqlite3.connect(root / "conversation_summaries.db")) as db, db:
            db.execute("CREATE TABLE conversation_summaries(conversation_id,workspace_uris,parent_conversation_id)")
            db.execute("INSERT INTO conversation_summaries VALUES ('demo',?,NULL)", (json.dumps([self.repo.as_uri()]),))
        self.assertEqual(self.collect("once")["added"], 1)
        original = self.events()[0]
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        subprocess.run(["git", "-C", self.repo, "config", "agentMemory.projectId", "other"], env=self.env, check=True)
        self.write(log, dict(event, step_index=2, content="second"))
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertIn(original, self.events())
        self.assertEqual({item[2] for item in self.events() if item[0] != original[0]}, {"second"})

    def test_replaying_antigravity_keeps_one_record_per_operation(self):
        log = self.home / ".gemini/antigravity-cli/brain/demo/.system_generated/logs/transcript_full.jsonl"
        event = dict(created_at="2099-01-01T00:00:00Z", type="ERROR_MESSAGE")
        self.write(log, dict(event, step_index=1, content="Missing file " + "x" * 5000))
        self.assertEqual(self.collect("once")["added"], 1)
        self.write(log, dict(event, step_index=2, content="Missing repository"))
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertIn("Missing file", str(self.events()))
        self.assertIn("failed", str(self.events()))
        self.assertNotIn("x" * 500, str(self.events()))

    def test_history_keeps_its_project_when_personal_memory_starts(self):
        def run(*args):
            return subprocess.check_output(args, cwd=self.repo, env=self.env, stdin=subprocess.DEVNULL, encoding="utf-8")

        run("git", "init", "-q")
        run("git", "remote", "add", "origin", "https://github.com/team/example.git")
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "jasmine"}})
        self.assertEqual(self.collect("once")["added"], 1)
        sql = [sys.executable, BIN / "memory-sqlite"]
        run(*sql, "init")
        slug = run(bash(), BIN.parent / "hooks/inject-memory.sh", "slug").strip()
        hits = json.loads(run(*sql, "--project", slug, "search", "jasmine"))
        self.assertEqual([row["body"] for row in hits], ["jasmine"])
        self.write(self.claude, {"type": "assistant", "cwd": str(self.repo), "message": {"content": "tea"}})
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(self.events(), [(slug, "assistant", "jasmine"), (slug, "assistant", "tea")])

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
        slug = run(bash(), BIN.parent / "hooks/inject-memory.sh", "slug",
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

    def test_automatic_review_context_never_becomes_a_user_request_on_resume(self):
        meta = {"content_item_kinds": ["user.text", "user.image"],
                "content_item_metadata": [{"provenance": {"type": "user"}}] * 2}
        prompt = "レビューしてください。\n" * 5000
        message = {"type": "response_item", "payload": {"type": "message", "role": "user",
                   "internal_chat_message_metadata_passthrough": meta,
                   "content": [{"type": "input_text", "text": prompt},
                               {"type": "input_image", "image_url": "data:image/png;base64,AAAA"}]}}
        self.write(self.codex, {"type": "session_meta", "payload": {"thread_source": "guardian_review",
                   "source": {"subagent": "guardian_review"}, "cwd": str(self.repo)}})
        self.collect("once")
        self.write(self.codex, message)
        self.write(self.codex.with_name("user.jsonl"), {"type": "session_meta",
                   "payload": {"thread_source": "user", "cwd": str(self.repo)}}, message)
        self.collect("once")
        self.assertEqual([(k, len(t)) for _, k, t in self.events()], [("user", len(prompt))])
        self.assertEqual(self.events()[0][2], prompt)

    def test_operation_log_keeps_commands_and_failed_exit_status_after_replay(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
                    "call_id": "call1", "input": 'text(await tools.exec_command({cmd:"cat missing.txt",workdir:"/project"}))'}},
                   {"type": "response_item", "payload": {"type": "custom_tool_call_output",
                    "call_id": "call1", "output": [{"type": "input_text", "text": json.dumps(
                        {"exit_code": 1, "output": "cat: missing.txt: No such file\n" + "x" * 50000})}]}})
        self.collect("once")
        events = self.events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][1], "tool")
        self.assertIn("cat missing.txt", events[0][2])
        self.assertIn("/project", events[0][2])
        self.assertIn("No such file", events[0][2])
        self.assertIn('"exit_code":1', events[0][2])
        self.assertLess(len(events[0][2]), 1000)
        self.codex.write_bytes(self.codex.read_bytes().replace(b'{"type":', b'{ "type":'))
        self.write(self.codex, {"type": "response_item", "payload": {"type": "message",
                   "role": "assistant", "content": "完了"}})
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual(len(self.events()), 2)

    def test_operation_targets_and_structured_outcomes(self):
        from memory_sources import operation
        target = dict(owner="team", repo="lib", path="file", ref="version")
        self.assertEqual(operation(json.dumps({"arguments": target}))["action"], target)
        for result in (dict(exit_code=0, output="Error: example"), dict(status="success"),
                       dict(isError=False, output="Failed test"), dict(is_error=False)):
            self.assertEqual(operation(json.dumps({"output": json.dumps(result)}))["status"], "success")

    def test_parallel_calls_keep_their_targets_and_failures(self):
        from memory_sources import operation
        call = 'tools.exec_command({cmd:"read a",workdir:"here"}), tools.exec_command({cmd:"read b"})'
        self.assertEqual(operation(json.dumps({"input": call}))["action"], call)
        long_call = call.replace("read a", "read a" + "x" * 1000)
        summary = operation(json.dumps({"input": long_call}))["action"]
        self.assertLess(summary.index("read a"), summary.index("here"))
        self.assertLess(summary.index("here"), summary.index("read b"))
        literal = """tools.exec_command({cmd:"rg 'exec_command(' src",workdir:"checkout"})"""
        self.assertIn("rg 'exec_command(' src", str(operation(json.dumps({"input": literal}))["action"]))
        example = "Chunk ID: abc123\nWall time: 0.01 seconds\nProcess exited with code 0\nOutput:\nProcess exited with code 1\n"
        self.assertEqual(operation(json.dumps({"output": example}))["status"], "success")
        ok = "Process exited with code 0\nOutput:\n" + "x"*500
        failed = "Process exited with code 1\nOutput:\nmissing b"
        old = "Exit code: 0\nWall time: 0.01 seconds\nOutput:\nExit code: 1"
        self.assertEqual(operation(json.dumps({"output": old}))["status"], "success")
        for output in ([ok, failed], [{"text": ok}, {"text": failed}]):
            result = operation(json.dumps({"output": output}))
            self.assertEqual(result["exit_code"], [0, 1])
            self.assertEqual(result["status"], "failed")
            self.assertIn("missing b", result["error"])

    def test_capacity_combines_different_observation_periods(self):
        earlier = self.codex.with_name("existing.jsonl")
        self.write(earlier, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE collection_start SET since=?", (time.time()-2*86400,))
            db.execute("INSERT INTO earlier_sessions VALUES (?)", (sha256(b"existing").digest(),))
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "hello"}})
        self.collect("once")
        usage = self.collect("capacity", "--usage")
        size = self.codex.stat().st_size
        self.assertEqual(usage["bytes"]["codex"], size)
        peer = self.home / "peer.json"
        peer.write_text(json.dumps(dict(usage, days=1)), encoding="utf-8")
        result = self.collect("capacity", "--peer-usage", peer)
        self.assertAlmostEqual(result["daily_source_bytes"]["codex"], size*1.5, delta=1)

    def test_projection_replays_saved_rows_without_writing_history(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                        "content": "保存した依頼"}},
                   {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                    "content": json.dumps(dict(outcome="ok", rationale="example", risk_level=0, user_authorization=1))}})
        self.collect("once")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("DELETE FROM transcript_offsets")
        before = self.db.read_bytes()
        result = self.collect("capacity")
        self.assertEqual(result["records"]["assistant"], 1)
        self.assertEqual(result["records"]["user"], 1)
        self.assertEqual(result["baseline_bytes"], len(before))
        self.assertGreater(result["projected_bytes"], len(before))
        self.assertEqual(self.db.read_bytes(), before)

    def test_operation_batches_resume_across_changed_read_boundaries(self):
        calls = [{"type": "response_item", "payload": {"type": "function_call", "name": "read",
                  "call_id": str(i), "arguments": json.dumps({"path": f"{i}.md"})}} for i in range(300)]
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}}, *calls[:100])
        self.collect("once")
        self.write(self.codex, *calls[100:])
        self.collect("once")
        self.codex.write_bytes(self.codex.read_bytes().replace(b'{"type":', b'{ "type":'))
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(sum(len(json.loads(t)["operations"]) for _, _, t in self.events()), 300)

    def test_claude_operation_does_not_store_attachment_data(self):
        self.write(self.claude, {"type": "user", "cwd": str(self.repo), "message": {"content": [
            {"type": "tool_result", "tool_use_id": "call", "content": [{"type": "image",
                "source": {"type": "base64", "data": "encoded"}}]},
        ]}})
        self.collect("once")
        self.assertNotIn("encoded", str(self.events()))
        self.assertIn("success", str(self.events()))

    def test_enable_marks_confirmed_review_context_for_search_after_sync(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo),
                   "thread_source": "guardian_review", "source": {"subagent": "guardian_review"}}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "internal_chat_message_metadata_passthrough": {
                        "content_item_kinds": ["user.text"],
                        "content_item_metadata": [{"provenance": {"type": "user"}}]},
                    "content": "過去の審査"}})
        self.codex.write_bytes(b"\n" + self.codex.read_bytes())
        self.collect("once")
        cli = [sys.executable, BIN / "memory-sqlite", "--project"]
        with closing(sqlite3.connect(self.db)) as db, db:
            source, project = db.execute("SELECT source, project FROM transcript_offsets").fetchone()
            db.execute("UPDATE transcript_offsets SET user_role='unknown'")
            db.execute("UPDATE collected_files SET accepted=1")
        cli.append(project)
        subprocess.check_output([*cli, "ingest", "codex", source, self.codex], env=self.env)
        self.assertEqual(len(json.loads(subprocess.check_output([*cli, "search", "審査"], env=self.env))), 1)
        self.collect("enable")
        self.collect("enable")
        packet = self.home / "records.zst"
        subprocess.check_output([*cli, "export", packet], env=self.env)
        cli[2:2] = ["--db", self.home / "copy.db"]
        subprocess.check_output([*cli, "merge", packet], env=self.env)
        self.assertEqual(json.loads(subprocess.check_output([*cli, "search", "審査"], env=self.env)), [])
        all_rows = json.loads(subprocess.check_output([*cli, "search", "審査", "--all"], env=self.env))
        self.assertEqual([r["body"] for r in all_rows], ["過去の審査"])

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

    @unittest.skipUnless(os.name == "nt", "Windows の作業履歴収集は Git Bash を必要としない")
    def test_project_identification_without_msys(self):
        subprocess.run(["git", "init", "-q", self.repo], check=True, env=self.env)
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", "https://example.org/team/sample.git"],
                       check=True, env=self.env)
        self.env["GIT_EXEC_PATH"] = str(self.home / "git/libexec/git-core")
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}},
                   {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "依頼"}})
        self.assertEqual(self.collect("once")["added"], 1)
        oid = subprocess.check_output(["git", "hash-object", "--stdin"], input=b"example.org/team/sample",
                                      cwd=self.repo, env=self.env).decode().strip()
        self.assertEqual(self.events(), [("repo-" + oid, "user", "依頼")])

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

    def test_moved_folder_does_not_reassign_materials(self):
        other = self.repo.parent / "other"
        other.mkdir()
        self.register_opencode_sessions(self.repo, other)
        self.collect("once")
        note = self.repo / "docs/evidence/proof.md"
        note.parent.mkdir(parents=True)
        note.write_text("first")
        self.assertEqual(self.collect("once")["added"], 1)
        (other / "docs").mkdir()
        note.parent.rename(other / "docs/evidence")
        self.assertEqual(self.collect("once")["added"], 0)
        self.assertEqual(len(self.events()), 1)

    def test_recall_groups_material_versions_across_upgrades(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/proof.md"
        note.parent.mkdir(parents=True)
        note.write_text("retention previous")
        self.assertEqual(self.collect("once")["added"], 1)
        project = self.events()[0][0]
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE events SET source=? WHERE kind='note'", (f"work/{project}/docs/evidence/proof.md",))
        note.write_text("retention currentversion")
        self.assertEqual(self.collect("once")["added"], 1)
        cli = [sys.executable, BIN / "memory-sqlite", "--project", project]
        for prompt in ("retention", "currentversion previous"):
            rows = subprocess.check_output([*cli, "recall"], input=prompt, env=self.env, encoding="utf-8")
            self.assertEqual([row["body"] for row in json.loads(rows)], ["retention currentversion"])
        results = json.loads(subprocess.check_output([*cli, "search", "retention"], env=self.env))
        self.assertCountEqual([row["body"] for row in results], ["retention previous", "retention currentversion"])

    def test_search_returns_one_version_when_a_peer_uses_the_older_material_name(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/proof.md"
        note.parent.mkdir(parents=True)
        note.write_text("shared version")
        self.assertEqual(self.collect("once")["added"], 1)
        project = self.events()[0][0]
        peer = Fixture()
        peer.setUp()
        self.addCleanup(peer.doCleanups)
        peer.collect("enable")
        cli = [sys.executable, BIN / "memory-sqlite", "--project", project]
        old = f"work/{project}/docs/evidence/proof.md"
        subprocess.run([*cli, "ingest", "note", old, note], env=peer.env, capture_output=True, check=True)
        for fixture in (peer, self, peer):
            subprocess.run([*cli, "sync", self.home / "exchange"], env=fixture.env, capture_output=True, check=True)
        for fixture in (self, peer):
            result = subprocess.check_output([*cli, "search", "shared version"], env=fixture.env)
            self.assertEqual([row["body"] for row in json.loads(result)], ["shared version"])

    def test_shared_project_materials_sync_once_across_distinct_homes(self):
        peer = Fixture()
        peer.setUp()
        self.addCleanup(peer.doCleanups)
        peer.collect("enable")
        for fixture in (self, peer):
            subprocess.run(["git", "init", "-q", fixture.repo], env=fixture.env, check=True)
            subprocess.run(["git", "-C", fixture.repo, "config", "agentMemory.projectId", "shared"],
                           env=fixture.env, check=True)
            fixture.write(fixture.codex, {"type": "session_meta", "payload": {"cwd": str(fixture.repo)}})
            fixture.collect("once")
            note = fixture.repo / "docs/evidence/proof.md"
            note.parent.mkdir(parents=True)
            note.write_text("first")
            self.assertEqual(fixture.collect("once")["added"], 1)
        project = self.events()[0][0]
        sync = [sys.executable, BIN / "memory-sqlite", "--project", project, "sync", self.home / "exchange"]
        for fixture in (self, peer, self):
            result = subprocess.run(sync, env=fixture.env, capture_output=True, check=True)
            self.assertEqual(json.loads(result.stdout)["added"], 0)
            self.assertEqual(fixture.events(), [(project, "note", "first")])

    def test_configured_workspace_survives_log_removal(self):
        outside = self.home / "outside/sub"
        outside.mkdir(parents=True)
        custom = self.home / "custom"
        custom.mkdir()
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(outside), "path": str(custom)}]))
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "recent", "cwd": str(outside)}})
        self.collect("once")
        subprocess.run(["git", "init", "-q", outside.parent], env=self.env, check=True)
        self.collect("once")
        (outside / "src").mkdir()
        self.codex.unlink()
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "recent", "cwd": str(outside / "src")}})
        self.collect("once")
        note = custom / "note.md"
        note.write_text("first")
        self.assertEqual(self.collect("once")["added"], 1)
        self.codex.unlink()
        note.write_text("second")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertCountEqual([text for _, _, text in self.events()], ["first", "second"])

        subprocess.run(["git", "init", "-q", outside], env=self.env, check=True)
        self.collect("once")
        (custom / "new.md").write_text("after")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertCountEqual([text for _, _, text in self.events()], ["first", "second", "after"])

    def test_standard_materials_survive_removing_a_configured_subdirectory(self):
        subprocess.run(["git", "init", "-q", self.repo], env=self.env, check=True)
        sub = self.repo / "nested"
        sub.mkdir()
        custom = self.home / "custom"
        custom.mkdir()
        config = self.home / ".config/agent-memory/materials.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps([{"cwd": str(sub), "path": str(custom)}]))
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "recent", "cwd": str(sub)}})
        self.collect("once")
        self.codex.unlink()
        config.write_text("[]")
        (custom / "other.md").write_text("unregistered")
        note = self.repo / "docs/evidence/new.md"
        note.parent.mkdir(parents=True)
        note.write_text("standard")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertEqual([text for _, _, text in self.events()], ["standard"])

    def test_status_identifies_a_broken_material_without_storing_its_name(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "recent", "cwd": str(self.repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/broken.json"
        note.parent.mkdir(parents=True)
        note.write_text("{")
        self.assertEqual(self.collect("once", code=1)["failed"], 1)
        errors = self.collect("status")["errors"]
        self.assertEqual(list(errors.values()), ["JSONDecodeError"])
        self.assertIn(note.as_posix(), next(iter(errors)))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertNotIn("broken.json", db.execute("SELECT source FROM collection_errors").fetchone()[0])
        note.write_text('{"text":"fixed"}')
        self.assertEqual(self.collect("once")["failed"], 0)
        self.assertFalse(self.collect("status")["errors"])

    def test_material_locations_are_not_kept_after_upgrade_or_restart(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "recent", "cwd": str(self.repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/private-folder/old-name.md"
        note.parent.mkdir(parents=True)
        note.write_text("first version")
        self.assertEqual(self.collect("once")["added"], 1)
        saved = self.events()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS transcript_directories (source TEXT PRIMARY KEY, cwd TEXT)")
            db.execute("INSERT INTO transcript_directories VALUES ('obsolete',?)", (str(self.repo),))
            db.execute("CREATE TABLE IF NOT EXISTS session_workspaces (id TEXT PRIMARY KEY, cwd TEXT)")
            db.execute("INSERT OR REPLACE INTO session_workspaces VALUES ('recent',?)", (str(self.repo),))
            db.execute("CREATE TABLE IF NOT EXISTS session_sources (source TEXT PRIMARY KEY, session_id TEXT)")
            db.execute("INSERT OR REPLACE INTO session_sources VALUES ('codex/rollout.jsonl','recent')")
            db.execute("CREATE TABLE IF NOT EXISTS checked_tools (digest BLOB PRIMARY KEY, stamp TEXT)")
            db.execute("INSERT INTO collected_files VALUES ('work/old/private-folder/unused.md','unused',0,0)")
        for command in ("once", "once", "status"):
            self.assertEqual(self.collect(command)["failed"], 0)
            self.assertEqual(self.events(), saved)
            with closing(sqlite3.connect(self.db)) as db:
                tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertFalse(tables & {"transcript_directories", "session_workspaces", "session_sources",
                                           "checked_tools"})
                for table in ("collected_files", "collection_errors", "events"):
                    for source, in db.execute(f"SELECT source FROM {table}"):
                        self.assertNotIn("private-folder", source)
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        self.codex.unlink()
        note.write_text("second version")
        self.assertEqual(self.collect("once")["added"], 1)
        self.assertCountEqual([text for _, _, text in self.events()], ["first version", "second version"])

    def test_a_late_write_from_the_previous_collector_is_removed(self):
        self.collect("once")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO collected_files VALUES ('work/project/private.md','old',0,0)")
            db.execute("INSERT INTO collection_errors VALUES ('custom/site/private.md','ValueError')")
        self.assertEqual(self.collect("once")["failed"], 0)
        with closing(sqlite3.connect(self.db)) as db:
            for table in ("collected_files", "collection_errors"):
                self.assertIsNone(db.execute(f"SELECT 1 FROM {table} WHERE source LIKE '%private.md'").fetchone())

    def test_unrelated_material_does_not_leave_a_file_record(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"id": "recent", "cwd": str(self.repo)}})
        self.collect("once")
        note = self.repo / "docs/evidence/unrelated.md"
        note.parent.mkdir(parents=True)
        note.write_text("---\nsession_id: not-active\n---\nignore")
        for _ in range(2):
            self.assertEqual(self.collect("once")["added"], 0)
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM collected_files").fetchone(), (1,))
            self.assertEqual(self.collect("status")["pending"], 0)
        note.write_text("eligible")
        self.assertEqual(self.collect("once")["added"], 1)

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

    def test_review_excerpt_starting_inside_a_character_keeps_the_rest(self):
        self.write(self.codex, {"type": "session_meta", "payload": {"cwd": str(self.repo)}})
        stage = self.repo / "notes/stage-1"
        (stage / "review").mkdir(parents=True)
        for name in ("spec.md", "acceptance.md"):
            (stage / name).touch()
        path = stage / "review/result.md"
        path.write_bytes(b"\xb8" + "確認結果\n".encode())
        self.assertEqual(self.collect("once")["failed"], 0)
        self.assertIn("\\xb8確認結果\n", [text for _, _, text in self.events()])
        self.assertEqual(self.collect("once")["added"], 0)


if __name__ == "__main__":
    unittest.main()
