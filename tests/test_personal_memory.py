from compression import zstd
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import unittest

import test_memory_decision as decisions

BIN = decisions.CLI.parent
SQLITE = BIN / "memory-sqlite"
HOOK = BIN.parent / "hooks/inject-memory.sh"


class PersonalMemoryTest(unittest.TestCase):
    def setUp(self):
        self.m = decisions.MemoryDecisionTest()
        self.addCleanup(self.m.doCleanups)
        self.m.setUp()
        self.home = Path(self.m.env["HOME"])
        self.m.env["USERPROFILE"] = str(self.home)
        self.m.env.update(CODEX_HOME=str(self.home / ".codex"), CLAUDE_CONFIG_DIR=str(self.home / ".claude"),
                          GHQ_ROOT=str(self.home / "repositories"), XDG_DATA_HOME=str(self.home / "data"),
                          XDG_STATE_HOME=str(self.home / ".local/state"))
        self.m.env.pop("AGENT_HISTORY_DB", None)

    def cmd(self, *args, input="", ok=True):
        res = subprocess.run(args, env=self.m.env, input=input, capture_output=True, encoding="utf-8")
        self.assertEqual(res.returncode == 0, ok, (res.returncode, res.stderr))
        return res.stdout

    def sql(self, *args):
        return json.loads(self.cmd(sys.executable, SQLITE, *args))

    def adopt(self):
        result = self.sql("adopt", self.m.repo)
        self.m.repo.rename(self.home / "retired")
        return result

    def hook(self, *args, **kwargs):
        return self.cmd(decisions.BASH, HOOK, *args, **kwargs)

    def test_init_creates_an_index_and_never_replaces_existing_memory(self):
        self.m.repo.rename(self.home / "retired")
        result = self.sql("init")
        draft = self.home / "draft"
        self.assertEqual(self.sql("checkout", draft)["revision"], result["revision"])
        self.assertEqual({p.name for p in draft.iterdir()}, {"MEMORY.md", "CORE.md", "CONVENTIONS.md"})
        self.assertIn("(CORE.md)", (draft / "MEMORY.md").read_text(encoding="utf-8"))
        self.m.cli("set", decisions.KEY, "--scope", "global", value="Local.")
        self.cmd(sys.executable, SQLITE, "init", ok=False)
        self.assertEqual(self.m.cli("get", decisions.KEY), "Local.\n")
        db = Path(result["db"])
        db.rename(db.with_suffix(".saved"))
        self.cmd(sys.executable, SQLITE, "init", ok=False)
        self.assertFalse(db.exists())

    def test_missing_store_does_not_read_git(self):
        self.assertEqual(self.m.cli("get", decisions.KEY, status=2), "")
        self.cmd(sys.executable, SQLITE, "status", ok=False)

    def test_interrupted_installation_warns_without_initializing_over_saved_state(self):
        state = self.home / ".local/state/agent-memory"
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        journal = state / "personal.sqlite3-journal"
        journal.write_bytes(b"unfinished")
        self.assertIn("personal-memory-warning", self.hook("lookup", input="{}"))
        self.cmd(sys.executable, SQLITE, "init", ok=False)
        self.assertEqual(journal.read_bytes(), b"unfinished")

    def test_adoption_preserves_pending_work_and_other_locks(self):
        for name, expected in (
                ("memory-write.lock", "memory-write.lock"),
                ("memory-write-state/handle.pending", "memory-write-state"),
                ("memory-write-jobs.lock", "memory-write-jobs.lock"),
                ("memory-write-jobs/1", "memory-write-jobs"),
                ("memory-write-failed/job", "memory-write-failed"),
                ("memory-write.lock.retired-other", "memory-write.lock.retired-"),
                ("memory-write-retirement.other", "memory-write-retirement.")):
            with self.subTest(name=name):
                path = self.m.repo / ".git" / name
                path.mkdir(parents=True)
                failed = subprocess.run([sys.executable, SQLITE, "adopt", self.m.repo], env=self.m.env,
                                        capture_output=True, encoding="utf-8")
                self.assertTrue(path.is_dir())
                path.rmdir()
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn(expected, failed.stderr)
                self.assertIn("docs/memory-sqlite.md", failed.stderr)
                self.assertFalse((self.home / ".local/state/agent-memory/personal.sqlite3").exists())
        self.assertEqual(self.sql("adopt", self.m.repo)["decisions"], 1)

    def test_adoption_stops_when_the_lock_was_replaced(self):
        replace = """
from pathlib import Path
import runpy, sys
cli, repo = sys.argv[1:]
sys.path.insert(0, str(Path(cli).parent))
sys.path.insert(0, str(Path(cli).parents[1] / "hooks/lib"))
import personal_memory
append = personal_memory.append
def interrupt(*args):
    lock = Path(repo) / ".git/memory-write.lock"
    lock.rename(lock.with_suffix(".original"))
    lock.mkdir()
    return append(*args)
personal_memory.append = interrupt
sys.argv = [cli, "adopt", repo]
runpy.run_path(cli, run_name="__main__")
"""
        self.cmd(sys.executable, "-c", replace, SQLITE, self.m.repo, ok=False)
        self.assertTrue((self.m.repo / ".git/memory-write.lock").is_dir())
        self.assertFalse((self.home / ".local/state/agent-memory/personal.sqlite3").exists())

    def test_setup_adopts_only_the_backed_up_clean_revision(self):
        rev = self.m.git("-C", self.m.repo, "rev-parse", "main").strip()
        self.m.write("CORE.md", "Pending")
        self.cmd(sys.executable, SQLITE, "adopt", self.m.repo, "--expected", rev, ok=False)
        self.assertFalse((self.home / ".local/state/agent-memory/personal.active").exists())
        self.m.commit()
        self.m.git("-C", self.m.repo, "push", "origin", "main")
        self.cmd(sys.executable, SQLITE, "adopt", self.m.repo, "--expected", rev, ok=False)
        latest = self.m.git("-C", self.m.repo, "rev-parse", "main").strip()
        self.assertEqual(self.sql("adopt", self.m.repo, "--expected", latest)["revision"], latest)

    def test_migration_reads_all_committed_files_without_checkout(self):
        self.m.write("archives/old.md", "Archived evidence")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        rev = self.m.git("-C", self.m.repo, "rev-parse", "main").strip()
        self.m.write("CORE.md", "Uncommitted")
        self.adopt()
        self.assertEqual((self.home / "retired/CORE.md").read_text(), "Uncommitted")
        status = self.sql("status")
        self.assertEqual((status["primary"], status["revision"], status["files"], status["decisions"]),
                         (True, rev, 5, 1))
        self.assertIn("Use A.", self.hook("core", input="{}"))
        self.assertIn("Archived evidence", self.hook("lookup", "archives/old.md"))
        self.assertIn("shell.md", self.hook("lookup", input='{"prompt":"experience"}'))

    def test_startup_before_first_collection_excludes_replaced_files(self):
        self.adopt()
        cwd = self.home / "outside"
        folder = cwd / "docs/evidence"
        folder.mkdir(parents=True)
        old = folder / "old.md"
        old.write_text("before")
        collector = [sys.executable, BIN / "memory-collector"]
        self.cmd(*collector, "enable")
        self.hook(input=json.dumps({"cwd": str(cwd)}))
        log = self.home / ".codex/sessions/current.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps({"type":"session_meta", "payload":{"cwd":str(cwd), "id":"current"}}) + "\n")
        temp = folder / "replacement"
        temp.write_text("before and after")
        temp.replace(old)
        (folder / "new.md").write_text("new")
        self.cmd(*collector, "once")
        db = sqlite3.connect(self.home / ".local/state/agent-memory/history.sqlite3")
        self.addCleanup(db.close)
        rows = db.execute("SELECT source, compressed FROM events JOIN bodies ON body = number").fetchall()
        self.assertEqual([zstd.decompress(data) for _, data in rows], [b"new"])
        self.assertNotIn("new.md", rows[0][0])

    def test_corrupt_database_blocks_lookup_and_patch_without_touching_git(self):
        result = self.sql("adopt", self.m.repo)
        draft = self.home / "draft"
        rev = self.sql("checkout", draft)["revision"]
        (draft / "shell.md").write_text("Replacement.")
        patch = self.home / "patch"
        patch.write_text(self.cmd(sys.executable, SQLITE, "diff", rev, draft, "shell.md"))
        Path(result["db"]).write_bytes(b"broken")
        self.assertIn("personal-memory-warning", self.hook("core", input="{}"))
        warning = json.loads(self.hook("lookup", input='{"prompt":"shell"}'))["hookSpecificOutput"]
        self.assertIn("personal-memory-warning", warning["additionalContext"])
        self.assertNotIn("Use A.", warning["additionalContext"])
        self.hook("search", "shell", ok=False)
        self.hook("lookup", "CORE.md", ok=False)
        self.cmd(sys.executable, SQLITE, "patch",
                 rev, patch, "memory: replacement", "shell.md", ok=False)
        self.assertEqual(rev, self.m.git("-C", self.m.remote, "rev-parse", "main").strip())
        self.assertTrue(patch.exists())

    def test_scoped_decisions_update_immediately_and_restore_creates_new_revision(self):
        base = self.adopt()["revision"]
        scope = ["--scope", "project:demo"]
        self.cmd(sys.executable, decisions.CLI, "set", decisions.KEY, *scope, input="Use B.")
        self.assertEqual(self.m.cli("get", decisions.KEY, *scope), "Use B.\n")
        self.assertEqual(self.m.cli("get", decisions.KEY), "Use A.\n")
        selected = self.sql("status")["revision"]
        self.m.cli("unset", decisions.KEY, *scope)
        self.assertEqual(self.m.cli("get", decisions.KEY, *scope), "Use A.\n")
        self.cmd(sys.executable, SQLITE, "restore", selected, "--base", base, ok=False)
        self.sql("restore", selected, "--base", self.sql("status")["revision"])
        self.assertEqual(self.m.cli("get", decisions.KEY, *scope), "Use B.\n")
        self.assertEqual(len(self.sql("revisions")), 4)

    def test_missing_database_cannot_reactivate_git(self):
        result = self.sql("adopt", self.m.repo)
        db = Path(result["db"])
        db.rename(db.with_suffix(".saved"))
        self.hook("lookup", "CORE.md", ok=False)
        self.m.cli("set", decisions.KEY, "--scope", "global", value="Use B.", status=2)
        self.assertIn("Use A.", self.m.git("-C", self.m.repo, "show", "main:CORE.md"))
        self.assertFalse(db.exists())

    def test_patch_is_atomic_and_rejects_unlisted_documents_or_stale_revision(self):
        self.adopt()
        draft = self.home / "draft"
        rev = self.sql("checkout", draft)["revision"]
        (draft / "extra.md").write_text("Added")
        (draft / "shell.md").write_text("# Shell\n\nNew experience.")
        patch = self.home / "patch"
        paths = ["shell.md", "extra.md"]
        patch.write_text(self.cmd(sys.executable, SQLITE, "diff", rev, draft, *paths))
        save = [sys.executable, SQLITE, "patch",
                rev, patch, "memory: record experience"]
        self.cmd(*save, "shell.md", ok=False)
        self.assertEqual(self.sql("status")["revision"], rev)
        self.cmd(*save, *paths)
        self.assertIn("Added", self.hook("lookup", "extra.md"))
        self.cmd(*save, *paths, ok=False)
        cases = [sys.executable, BIN / "memory-cases.py", "--guidance-repo", self.m.remote]
        audit = json.loads(self.cmd(*cases, "audit"))
        self.assertIn("New experience.", [x["excerpt"] for x in audit["catalog"]])
        self.cmd(*cases, "ack", audit["fingerprint"])
        self.assertEqual(json.loads(self.cmd(*cases, "audit"))["status"], "unchanged")

        saved = self.sql("status")["revision"]
        self.sql("restore", rev, "--base", saved)
        recovered = self.home / "recovered"
        self.sql("checkout", recovered)
        self.assertEqual((recovered / "shell.md").read_text(), "# Shell\n\nAn experience.\n")
        self.assertFalse((recovered / "extra.md").exists())
        self.sql("restore", saved, "--base", self.sql("status")["revision"])
        self.assertIn("Added", self.hook("lookup", "extra.md"))

    def test_invalid_decision_and_sensitive_body_leave_no_revision(self):
        self.adopt()
        self.m.cli("set", decisions.KEY, "--scope", "global", value="token: " + "x" * 12, status=2)
        draft = self.home / "draft"
        rev = self.sql("checkout", draft)["revision"]
        (draft / "shell.md").write_text(decisions.MARK + "Conflicting value.\n")
        patch = self.home / "patch"
        patch.write_text(self.cmd(sys.executable, SQLITE, "diff", rev, draft, "shell.md"))
        self.cmd(sys.executable, SQLITE, "patch",
                 rev, patch, "memory: invalid", "shell.md", ok=False)
        self.assertEqual(self.sql("status")["revision"], rev)

    def test_github_variant_uses_one_snapshot_for_project_lookup(self):
        project = self.home / "project"
        self.m.git("init", "-q", project)
        self.m.git("-C", project, "remote", "add", "origin", "git@github.com:Team/Demo.git")
        self.m.write("projects/github.com-team-demo.md", "---\nrepository: github.com/team/demo\n---\n"
                     "Chosen.\n<!-- decision: EXAMPLE -->\n")
        self.m.write("projects/repo-abc.md", "---\nrepository: github.com/team/other\n---\nOther.\n")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        self.adopt()
        event = json.dumps({"cwd": str(project)})
        self.assertEqual(self.hook("slug", input=event).strip(), "github.com-team-demo")
        self.assertIn("Use A.", self.hook("core", input=event))
        for mode in ("startup", "project"):
            output = self.hook(mode, input=event)
            self.assertIn("Chosen.", output)
            self.assertNotIn("Other.", output)

    def test_startup_includes_only_applicable_decisions_from_other_documents(self):
        project = self.home / "project"
        self.m.git("init", "-q", project)
        self.m.git("-C", project, "remote", "add", "origin", "https://github.com/team/demo.git")
        self.m.write("projects/github.com-team-demo.md", "---\nrepository: github.com/team/demo\n---\nChosen.\n")
        self.m.write("shell.md", "# Shell\n\nAn experience.\n\n"
                     "<!-- decision: shell.output -->\n- Keep output.\n  Include warnings.\n- Example.\n"
                     "<!-- decision: shell.output scope=project:github.com-team-demo -->\nUse local format.\n"
                     "<!-- decision: shell.output scope=project:other -->\nOther project.\n"
                     "<!-- decision: shell.output scope=env:demo -->\nOther environment.\n")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        self.adopt()
        settings = json.loads((BIN.parents[1] / "claude/settings.json").read_text(encoding="utf-8"))
        claude = [hook["command"].split()[-1] for group in settings["hooks"]["SessionStart"]
                  for hook in group["hooks"] if "inject-memory.sh" in hook["command"]]
        for modes in (["startup"], claude):
            event = json.dumps({"cwd": str(project), "session_id": modes[0], "prompt": "shell.md",
                                "memory_lookup_manual": True})
            with self.subTest(modes=modes):
                output = "".join(self.hook(mode, input=event) for mode in modes)
                self.assertEqual(output.count("Keep output.\n  Include warnings."), 1)
                self.assertIn("Use local format.", output)
                self.assertIn("project:github.com-team-demo", output)
                self.assertIn("global", output)
                self.assertIn("shell.md", output)
                for text in ("An experience.", "Example.", "Other project.", "Other environment.", "<!-- decision:"):
                    self.assertNotIn(text, output)
                self.assertIn("An experience.", self.hook("lookup", input=event))
        self.m.cli("unset", "shell.output", "--scope", "global")
        self.assertNotIn("Keep output.", self.hook("startup", input=event))

    def test_startup_omits_other_scopes_from_core_and_project_until_requested(self):
        project = self.home / "project"
        self.m.git("init", "-q", project)
        self.m.git("-C", project, "remote", "add", "origin", "https://github.com/team/demo.git")
        self.m.write("CORE.md", "# Core\n" + decisions.MARK + "Use A.\n"
                     "<!-- decision: shell.choice scope=env:lab -->\nLab only.\n"
                     "<!-- decision: shell.choice scope=project:other -->\nOther only.\n\nGeneral context.\n")
        self.m.write("MEMORY.md", "- [Core](CORE.md)\n- [Project](projects/github.com-team-demo.md)\n")
        self.m.write("projects/github.com-team-demo.md", "---\nrepository: github.com/team/demo\n---\n"
                     "# Project\n<!-- decision: build -->\nBuild here.\n"
                     "<!-- decision: build scope=project:github.com-team-demo/env:lab -->\nLab build.\n")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        self.adopt()
        for modes in (["startup"], ["core", "rules", "project"]):
            event = {"cwd": str(project), "session_id": modes[0]}
            with self.subTest(modes=modes):
                output = "".join(self.hook(mode, input=json.dumps(event)) for mode in modes)
                self.assertIn("Use A.", output)
                self.assertIn("General context.", output)
                self.assertIn("Build here.", output)
                for text in ("Lab only.", "Other only.", "Lab build."):
                    self.assertNotIn(text, output)
                event.update(memory_lookup_manual=True, prompt="CORE.md projects/github.com-team-demo.md")
                manual = self.hook("lookup", input=json.dumps(event))
                self.assertIn("Lab only.", manual)
                self.assertIn("Lab build.", manual)

    def test_claude_startup_delivers_long_core_without_marking_an_excerpt_as_read(self):
        first = "First rule.\n" + "🌸" * 2600
        last = "Last rule.\n" + "🌸" * 2600
        self.m.write("CORE.md", "# Core\n" + decisions.MARK + first +
                     "\n\n<!-- decision: shell.last -->\n" + last + "\n")
        self.m.write("shell.md", "<!-- decision: shell.extra -->\nOutside core.\n")
        self.m.commit()
        self.adopt()
        event = '{"session_id":"split","prompt":"CORE.md","memory_lookup_manual":true}'
        core = self.hook("core", input=event)
        self.assertIn(first, core)
        self.assertIn("Last rule.", self.hook("lookup", input=event))
        rules = self.hook("rules", input=event)
        self.assertIn(last, rules)
        self.assertIn("Outside core.", rules)
        for output in (core, rules):
            self.assertLessEqual(len(output.encode("utf-16-le")), 20000)

    def test_split_core_can_be_recovered_if_a_save_intervenes(self):
        self.m.write("CORE.md", "# Core\n" + decisions.MARK + "A" * 8500 +
                     "\n\n<!-- decision: shell.last -->\nLast.\n" + "B" * 2000 + "\n")
        self.m.commit()
        revision = self.adopt()["revision"]
        first = self.hook("core")
        self.m.cli("set", decisions.KEY, "--scope", "global", value="Updated.")
        self.assertNotIn(revision, self.hook("rules"))
        command = next(line for line in first.splitlines() if revision + " CORE.md" in line)
        restored = self.cmd(*shlex.split(command))
        self.assertIn("Last.", restored)
        self.assertNotIn("Updated.", restored)

    def test_many_overflowing_sources_can_recover_only_the_original_rules(self):
        names = [f"topic-{i}.md" for i in range(100)]
        self.m.write("MEMORY.md", "".join(f"- [Topic]({name})\n" for name in names))
        for i, name in enumerate(names):
            self.m.write(name, f"<!-- decision: item.{i} -->\nRule {i}. " + "x" * 300 +
                         "\n\nPrivate example.\n<!-- decision: other scope=env:lab" + str(i) + " -->\nLab only.\n")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        revision = self.adopt()["revision"]
        output = self.hook("rules")
        self.assertLessEqual(len(output.encode("utf-16-le")), 20000)
        command = next(line for line in output.splitlines() if revision in line and " --rules " in line)
        self.m.cli("set", "item.0", "--scope", "global", value="Updated.")
        restored = self.cmd(*shlex.split(command))
        if os.name == "nt":
            commands = [line for line in output.splitlines() if line.startswith("& ") and revision in line]
            self.assertEqual(len(commands), 1)
            for shell in ("powershell.exe", "pwsh.exe"):
                with self.subTest(shell=shell):
                    result = self.cmd(shell, "-NoProfile", "-NonInteractive", "-Command", commands[0])
                    self.assertIn("Rule 99.", result)
                    self.assertNotIn("Updated.", result)
        for i in range(len(names)):
            self.assertIn(f"Rule {i}.", restored)
        for text in ("Updated.", "Private example.", "Lab only."):
            self.assertNotIn(text, restored)

    def test_oversized_startup_keeps_applicable_rules_and_pinned_documents(self):
        self.m.write("CORE.md", "x" * 21500 + "\n" + decisions.MARK + "Use A.\n")
        self.m.commit()
        revision = self.adopt()["revision"]
        core = self.hook("core", input="{}")
        self.assertIn("Use A.", core)
        self.assertIn(revision + " CORE.md", core)
        self.assertLessEqual(len(core.encode("utf-16-le")), 20000)

    def test_claude_never_silently_omits_an_overflowing_decision_source(self):
        self.m.write("MEMORY.md", "- [Shell](shell.md)\n- [Terminal](terminal.md)\n")
        self.m.write("shell.md", "<!-- decision: shell.extra -->\n" + "x" * 9650 + "\n")
        self.m.write("terminal.md", "<!-- decision: terminal.extra -->\n" + "y" * 12000 + "\n")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        revision = self.adopt()["revision"]
        output = self.hook("rules", input="{}")
        self.assertLessEqual(len(output.encode("utf-16-le")), 20000)
        self.assertIn(revision + " terminal.md", output)
        self.assertTrue("x" * 9650 in output or revision + " shell.md" in output)

    def test_oversized_codex_rule_does_not_displace_shorter_documents(self):
        self.m.write("shell.md", "<!-- decision: shell.extra -->\n" + "x" * 121000 + "\n")
        self.m.commit()
        revision = self.adopt()["revision"]
        output = self.hook("startup", input="{}")
        self.assertLessEqual(len(output.encode()), 120000)
        self.assertIn(revision + " shell.md", output)
        command = next(line for line in output.splitlines() if revision + " shell.md" in line)
        self.assertIn("x" * 121000, self.cmd(*shlex.split(command)))
        self.assertIn("# Core", output)
        self.assertIn("Use A.", output)

    def test_receiving_a_project_document_keeps_the_same_work_history(self):
        project = self.home / "project"
        self.m.git("init", "-q", project)
        self.m.git("-C", project, "remote", "add", "origin", "https://github.com/team/demo.git")
        self.sql("init")
        event = json.dumps({"cwd": str(project), "prompt": "jasmine"})
        before = self.hook("slug", input=event).strip()
        collector = [sys.executable, BIN / "memory-collector"]
        self.cmd(*collector, "enable")
        log = self.home / ".claude/projects/demo/session.jsonl"
        log.parent.mkdir(parents=True)

        def append(text):
            with log.open("a", encoding="utf-8") as stream:
                print(json.dumps({"type": "assistant", "cwd": str(project), "message": {"content": text}}), file=stream)
            self.assertEqual(json.loads(self.cmd(*collector, "once"))["added"], 1)

        note = self.home / "note.md"
        note.write_text("jasmine peer")
        self.sql("--project", "github.com-team-demo", "ingest", "note", "tea", note)
        append("jasmine first")
        initial = self.hook("lookup", input=event)
        self.assertNotIn("jasmine first", initial)
        self.assertNotIn("jasmine peer", initial)
        shared = self.home / "shared"
        shared.mkdir(mode=0o700)
        peer = self.home / "peer"
        peer.mkdir()
        self.m.write("projects/github.com-team-demo.md", "---\nrepository: github.com/team/demo\n---\nReceived.\n")
        self.m.git("-C", self.m.repo, "add", ".")
        self.m.commit()
        for args in (("adopt", self.m.repo), ("sync-personal", shared)):
            subprocess.run([sys.executable, SQLITE, *args], env={**self.m.env, "HOME": str(peer),
                           "USERPROFILE": str(peer)}, capture_output=True, check=True)
        self.sql("sync-personal", shared, "--receive-only")
        startup = self.hook("project", input=event)
        self.assertIn("Received.", startup)
        self.assertIn("--project " + before, startup)
        after = self.hook("slug", input=event).strip()
        self.assertEqual(after, "github.com-team-demo")
        self.assertNotIn("jasmine first", self.hook("lookup", input=event))
        append("jasmine next")
        original = self.sql("--project", before, "search", "jasmine")
        self.assertCountEqual([row["body"] for row in original], ["jasmine first", "jasmine next"])
        note.write_text("jasmine unrelated")
        self.sql("--project", "elsewhere", "ingest", "note", "tea", note)
        output = self.hook("lookup", input=event)
        self.assertNotIn("jasmine unrelated", output)
        names = self.hook("history-projects", input=event).splitlines()
        self.assertIn(before, names)
        self.assertIn(after, names)
        hits = self.sql(*(arg for name in names for arg in ("--project", name)), "search", "jasmine")
        expected = ["jasmine first", "jasmine next", "jasmine peer"]
        self.assertCountEqual([row["body"] for row in hits], expected)
        for text in expected:
            self.assertNotIn(text, output)

    def test_history_is_limited_to_identified_project_and_honors_opt_out(self):
        project = self.home / "project"
        self.m.git("init", "-q", project)
        self.m.git("-C", project, "config", "agentMemory.projectId", "demo")
        self.adopt()
        prompt = json.dumps({"cwd": str(project), "prompt": "jasmine"})
        slug = self.hook("slug", input=prompt).strip()
        self.assertTrue(slug.startswith("repo-"))
        for name, note in ((slug, "jasmine tea"), ("elsewhere", "jasmine flower")):
            path = self.home / "note.md"
            path.write_text(note)
            self.sql("--project", name, "ingest", "note", "tea", path)
        output = self.hook("lookup", input=prompt)
        self.assertNotIn("jasmine tea", output)
        self.assertNotIn("jasmine flower", output)
        self.assertEqual([r["body"] for r in self.sql("--project", slug, "search", "jasmine")], ["jasmine tea"])
        self.assertIn("--project " + slug, self.hook("project", input=prompt))
        self.m.env["AGENT_HISTORY_DB"] = ""
        self.assertNotIn("jasmine tea", self.hook("lookup", input=prompt))
        self.assertNotIn("--project " + slug, self.hook("project", input=prompt))

    def test_missing_marker_does_not_route_writes_to_git(self):
        db = Path(self.sql("adopt", self.m.repo)["db"])
        db.with_suffix(".active").rename(db.with_suffix(".hidden"))
        self.m.cli("set", decisions.KEY, "--scope", "global", value="Use C.", status=2)
        self.assertIn("Use A.", self.m.git("-C", self.m.repo, "show", "main:CORE.md"))

    def test_backup_does_not_copy_unrelated_sqlite_files(self):
        path = self.home / "unrelated.sqlite3"
        db = sqlite3.connect(path)
        db.execute("create table unrelated(id integer not null primary key)")
        db.close()
        destination = self.home / "backup"
        self.cmd(sys.executable, SQLITE, "--db", path, "backup", destination, ok=False)
        self.assertFalse(destination.exists())

    def test_backup_includes_pinned_body_after_later_edits(self):
        original = "Old experience.\n" * 1200 + decisions.MARK + "Use A.\n"
        self.m.write("CORE.md", original)
        self.m.commit()
        result = self.adopt()
        out = json.loads(self.hook("lookup", "CORE.md"))["hookSpecificOutput"]["additionalContext"]
        command = shlex.split(out.splitlines()[-1])
        self.m.cli("set", decisions.KEY, "--scope", "global", value="Use C.")
        self.assertEqual(self.cmd(*command), original)
        backup = self.home / "saved.sqlite3"
        self.sql("--db", result["db"], "backup", backup)
        self.m.cli("set", decisions.KEY, "--scope", "global", value="Use D.")
        os.replace(backup, result["db"])
        self.assertEqual(self.m.cli("get", decisions.KEY), "Use C.\n")
        self.assertEqual(self.cmd(*command), original)
        self.assertEqual(len(self.sql("revisions")), 2)

    def test_adoption_rejects_unfinished_queue_and_preserves_source(self):
        queue = self.m.repo / ".git/memory-write-jobs"
        queue.mkdir()
        (queue / "pending").write_text("unfinished")
        self.cmd(sys.executable, SQLITE, "adopt", self.m.repo, ok=False)
        self.cmd(sys.executable, SQLITE, "status", ok=False)
        self.assertEqual((queue / "pending").read_text(), "unfinished")


if __name__ == "__main__":
    unittest.main()
