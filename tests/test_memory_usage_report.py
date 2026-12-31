import importlib.util
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


sys.dont_write_bytecode = True

source = Path(__file__).resolve().parents[1] / "agent-shared/bin/memory-usage-report.py"
spec = importlib.util.spec_from_file_location("memory_usage_report", source)
usage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usage)


def lookup_context(candidates):
    return ("[記憶検索] 確定済み記憶の語句検索: 3件一致、本文取得0件。\n<personal-memory-index>\n# Memory Index\n"
            "</personal-memory-index>\n語句検索の候補（この hook では本文を注入しない、関連性は未判定）: "
            + ", ".join(candidates) + "\n本文の自動注入は行わない。")


class MemoryUsageReportTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.documents = {"MEMORY.md": "# Memory Index\n", "CORE.md": "core\n", "a.md": "alpha\n",
                          "b.md": "bravo\n", "projects/p.md": "project\n", "rare.md": "x" * 40}
        self.revision = "0123456789abcdef0123456789abcdef01234567"
        self.claude = root / "claude"
        self.codex = root / "codex"
        self.claude.mkdir()
        self.codex.mkdir()

    def tearDown(self):
        self.directory.cleanup()

    def write_jsonl(self, path, records):
        path.write_text("\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n", encoding="utf-8")

    def test_report_reads_the_requested_sqlite_revision(self):
        home = Path(self.directory.name)
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
        library = source.parents[1] / "hooks/lib"
        setup = r"""import os, sys
os.umask(0o077)
sys.path.insert(0, sys.argv[1])
import personal_memory
personal_memory.adopt("original", {"MEMORY.md": "# Memory Index\n", "a.md": "alpha\n"}, lambda: None)
with personal_memory.connect(write=True) as db:
    personal_memory.append(db, "newer", {"MEMORY.md": "# Changed Index\n", "b.md": "bravo\n"}, "new revision")
"""
        subprocess.run([sys.executable, "-B", "-c", setup, str(library)], env=env, check=True)
        batch = home / "batch"
        result = subprocess.run([sys.executable, "-B", source, "--review-batch", batch, "--json", "original"],
                                env=env, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual((report["revision"], report["index_chars"], set(report["files"])), ("original", 15, {"a.md"}))
        self.assertTrue((batch / "checkpoint.json").is_file())

    def test_review_window_resumes_after_verified_prefix_and_retains_partial_line(self):
        path = self.claude / "session.jsonl"
        first = '{"type":"user","message":"old"}\n'
        second = '{"type":"user","message":"new"}\n'
        path.write_text(first + second[:-2], encoding="utf-8")
        start, end, lines, checkpoint = usage.transcript_window(str(path), None)
        self.assertEqual((start, end, lines), (0, 1, [first]))

        path.write_text(first + second, encoding="utf-8")
        start, end, lines, _ = usage.transcript_window(str(path), checkpoint)
        self.assertEqual((start, end, lines), (1, 2, [first, second]))

        rewritten = first.replace('old', 'edit')
        path.write_text(rewritten + second, encoding="utf-8")
        start, end, lines, _ = usage.transcript_window(str(path), checkpoint)
        self.assertEqual((start, end, lines), (0, 2, [rewritten, second]))

    def test_review_batch_reuses_prefix_for_both_clients_and_keeps_source_locations(self):
        claude = self.claude / "chat.jsonl"
        codex = self.codex / "chat.jsonl"
        previous_path = Path(self.directory.name) / "first"
        next_path = Path(self.directory.name) / "second"
        old = {"type": "user", "message": {"content": "old preference"}}
        latest = {"type": "user", "message": {"content": "new preference"}}
        self.write_jsonl(claude, [old])
        self.write_jsonl(codex, [{"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "Codex preference"}]}}])
        arguments = (self.documents, self.revision, [str(self.claude)], [str(self.codex)], "2026-01-01")
        usage.build_report(*arguments, review_batch=previous_path)
        self.write_jsonl(claude, [old, latest])
        usage.build_report(*arguments, review_batch=next_path, confirmed=previous_path / "checkpoint.json")

        messages = [json.loads(line) for line in (next_path / "messages.jsonl").read_text().splitlines()]
        self.assertEqual([(message["line"], message["text"]) for message in messages], [(2, "new preference")])
        checkpoint = json.loads((next_path / "checkpoint.json").read_text())
        self.assertEqual(sorted(row["lines"] for row in checkpoint["transcripts"].values()), [1, 2])

    @unittest.skipIf(usage.zstd is None, "Python does not support zstd")
    def test_review_batch_recognizes_a_transcript_after_compression(self):
        active = self.codex / "chat.jsonl"
        self.write_jsonl(active, [{"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": "already reviewed"}]}}])
        confirmed = Path(self.directory.name) / "confirmed"
        resumed = Path(self.directory.name) / "resumed"
        arguments = (self.documents, self.revision, [], [str(self.codex)], "")
        usage.build_report(*arguments, review_batch=confirmed)
        active.with_suffix(".jsonl.zst").write_bytes(usage.zstd.compress(active.read_bytes()))
        active.unlink()
        report = usage.build_report(*arguments, review_batch=resumed, confirmed=confirmed / "checkpoint.json")
        self.assertEqual(report["review_batch"], {"messages": 0, "failures": 0})

    def test_review_batch_excludes_only_classified_codex_context(self):
        def message(items, kinds, sources):
            return {"type": "response_item", "payload": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": text} for text in items],
                "internal_chat_message_metadata_passthrough": {
                    "content_item_kinds": kinds,
                    "content_item_metadata": [{"provenance": {"type": source}} for source in sources],
                },
            }}

        self.write_jsonl(self.codex / "chat.jsonl", [
            message(["attached instructions", "attached environment"],
                    ["agents_md.instructions", "environments.environment_context"], ["agents_md", "harness"]),
            message(["keep my preference", "attached instructions", "keep my goal"],
                    ["user.text", "agents_md.instructions", "user.goal"], ["user", "agents_md", "harness"]),
            message(["keep when provenance conflicts"], ["agents_md.instructions"], ["user"]),
            message(["keep when metadata is incomplete"], ["agents_md.instructions"], []),
        ])
        batch = Path(self.directory.name) / "batch"
        usage.build_report(self.documents, self.revision, [], [str(self.codex)], "", review_batch=batch)
        messages = [json.loads(line) for line in (batch / "messages.jsonl").read_text().splitlines()]
        self.assertEqual([(message["line"], message["text"]) for message in messages], [
            (2, "keep my preference\nkeep my goal"),
            (3, "keep when provenance conflicts"),
            (4, "keep when metadata is incomplete"),
        ])
        review_range = json.loads((batch / "ranges.jsonl").read_text())
        self.assertEqual((review_range["first_line"], review_range["last_line"]), (1, 4))

    def test_review_batch_with_invalid_complete_record_withholds_checkpoint(self):
        batch = Path(self.directory.name) / "batch"
        (self.claude / "chat.jsonl").write_text("{broken}\n", encoding="utf-8")
        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "", review_batch=batch)
        self.assertEqual(report["review_batch"]["failures"], 1)
        self.assertTrue((batch / "failures.json").is_file())
        self.assertFalse((batch / "checkpoint.json").exists())

    def test_result_after_checkpoint_is_counted_without_repeating_preceding_prompt(self):
        path = self.claude / "active.jsonl"
        root = Path(self.directory.name)
        args = (self.documents, self.revision, [str(self.claude)], [], "")
        prompt = {"type": "attachment", "attachment": {"type": "hook_additional_context",
                  "hookEvent": "UserPromptSubmit", "content": [lookup_context(["a.md"])]}}
        call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "read-1", "name": "Bash",
                 "input": {"command": f"git -C ~/.claude/memory show {self.revision}:a.md"}}]}}
        response = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "read-1"}]}}
        self.write_jsonl(path, [prompt, call])
        first = usage.build_report(*args, review_batch=root / "first")
        self.write_jsonl(path, [prompt, call, response])
        next_report = usage.build_report(*args, review_batch=root / "next", confirmed=root / "first/checkpoint.json")
        self.assertEqual((first["prompts"], first["retrieved_total"]), (1, 0))
        self.assertEqual((next_report["prompts"], next_report["files"]["a.md"]["retrieved"],
                          next_report["continued_turn_retrievals"]), (0, 1, 1))
        ranges = [json.loads(line) for line in (root / "next/ranges.jsonl").read_text().splitlines()]
        self.assertEqual([(item["first_line"], item["last_line"], item["messages"], item["tool_outputs"])
                          for item in ranges], [(3, 3, 0, [3])])

        prompt["timestamp"] = call["timestamp"] = "2026-11-28T00:00:00Z"
        response["timestamp"] = "2026-11-29T00:00:00Z"
        self.write_jsonl(path, [prompt, call, response])
        since = usage.build_report(*args[:4], "2026-11-29", review_batch=root / "since")
        self.assertEqual((since["prompts"], since["continued_turn_retrievals"]), (0, 1))

    def test_claude_prompt_retrievals_are_attributed_to_the_preceding_lookup(self):
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md", "b.md"])]}},
            {"type": "assistant", "timestamp": "2026-10-30T00:00:01Z", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash",
                 "input": {"command": f"git -C ~/.claude/memory show {self.revision}:a.md"}},
                {"type": "tool_use", "id": "t2", "name": "Bash",
                 "input": {"command": f"git -C ~/.claude/memory show {self.revision}:missing.md"}}]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:02Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "alpha"},
                {"type": "tool_result", "tool_use_id": "t2", "content": "fatal"}]}},
            {"type": "attachment", "timestamp": "2026-10-30T00:01:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["b.md"])]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual(report["prompts"], 2)
        self.assertEqual(report["prompts_with_retrieval"], 1)
        self.assertEqual(report["files"]["a.md"]["retrieved"], 1)
        self.assertEqual(report["files"]["a.md"]["candidate"], 1)
        self.assertEqual(report["files"]["b.md"]["candidate"], 2)
        self.assertNotIn("missing.md", report["files"])

    def test_codex_lookups_and_delivered_bodies_count_as_retrievals(self):
        self.write_jsonl(self.codex / "rollout.jsonl", [
            {"type": "response_item", "timestamp": "2026-10-30T00:00:00Z",
             "payload": {"type": "message", "role": "developer",
                         "content": [{"type": "input_text", "text": lookup_context(["a.md"])}]}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:01Z",
             "payload": {"type": "function_call", "name": "shell", "call_id": "c1",
                         "arguments": json.dumps({"command": "bash ~/.agent-shared/hooks/inject-memory.sh lookup 'projects/p.md'"})}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:02Z",
             "payload": {"type": "function_call_output", "call_id": "c1", "output": json.dumps(
                 {"output": '<retrieved-memory path="projects/p.md">\nproject\n</retrieved-memory>',
                  "metadata": {"exit_code": 0}})}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:03Z",
             "payload": {"type": "function_call", "name": "shell", "call_id": "c2",
                         "arguments": json.dumps({"command": "bash ~/.agent-shared/hooks/inject-memory.sh lookup '記憶 システム'"})}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:04Z",
             "payload": {"type": "function_call_output", "call_id": "c2", "output": json.dumps(
                 {"output": json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext":
                     '<retrieved-memory path="b.md">\n全文取得\nbravo\n</retrieved-memory>'}}, ensure_ascii=False),
                  "metadata": {"exit_code": 0}})}},
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["prompts"], 1)
        self.assertEqual(report["prompts_with_retrieval"], 1)
        self.assertEqual(report["files"]["projects/p.md"]["retrieved"], 1)
        self.assertEqual(report["files"]["projects/p.md"]["outside"], 1)
        self.assertEqual(report["files"]["b.md"]["retrieved"], 1)
        self.assertEqual(report["files"]["a.md"]["retrieved"], 0)

    def test_every_memory_file_is_listed_with_its_size_even_when_never_used(self):
        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["prompts"], 0)
        self.assertEqual(report["files"]["rare.md"], {"chars": 40, "retrieved": 0, "candidate": 0, "outside": 0})
        self.assertNotIn("MEMORY.md", report["files"])
        self.assertEqual(report["index_chars"], len("# Memory Index\n"))

    def test_candidate_search_is_understood_without_counting_a_read(self):
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            self.exec_call("search", "bash ~/.agent-shared/hooks/inject-memory.sh search 'キーワード'"),
            self.exec_output("search", 0, "a.md\nb.md\n"),
        ])
        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")
        self.assertEqual(report["retrieved_total"], 0)
        self.assertEqual(report["unparsed_commands"], 0)

    def test_native_lookup_counts_only_the_returned_document(self):
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            self.exec_call("search", """python3 -B "$HOME/.agent-shared/hooks/lib/search-memory.py" search 'lookup'"""),
            self.exec_output("search", 0, "a.md\nb.md\n"),
            self.exec_call("query", """& 'C:/Program Files/Python/python.exe' -B "$HOME/.agent-shared/hooks/lib/search-memory.py" lookup a.md"""),
            self.exec_output("query", 0, '<retrieved-memory path="a.md">\n全文取得\n本文\n</retrieved-memory>'),
        ])
        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")
        self.assertEqual(report["files"]["a.md"]["retrieved"], 1)
        self.assertEqual(report["retrieved_total"], 1)
        self.assertEqual(report["unparsed_commands"], 0)

    def test_codex_counts_utf8_paths_from_lookup_json_after_shell_warnings(self):
        self.documents["検索.md"] = "本文\n"
        hook_stdout = json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": (
            '[記憶検索] 確定済み記憶の語句検索: 1件一致、本文取得1件。\n'
            r'<retrieved-memory path="\u691c\u7d22.md">' + "\n全文取得\n本文\n</retrieved-memory>"
        )}}, ensure_ascii=False)
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            self.exec_call("query", "bash ~/.agent-shared/hooks/inject-memory.sh lookup search"),
            self.exec_output("query", 0, "PowerShell startup warning\n" + hook_stdout),
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["retrieved_total"], 1)
        self.assertEqual(report["files"]["検索.md"]["retrieved"], 1)

    def test_instructions_quoting_the_marker_are_not_hook_output(self):
        self.write_jsonl(self.codex / "rollout.jsonl", [
            {"type": "response_item", "timestamp": "2026-10-30T00:00:00Z",
             "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text":
                         "# AGENTS.md instructions\n- 毎入力の `[記憶検索]` と索引を確認する。\n語句検索の候補: a.md"}]}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:01Z",
             "payload": {"type": "message", "role": "developer",
                         "content": [{"type": "input_text", "text": lookup_context(["b.md"])}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["prompts"], 1)
        self.assertEqual(report["files"]["a.md"]["candidate"], 0)

    def test_only_successful_reads_of_the_memory_repository_count_as_retrievals(self):
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
            {"type": "assistant", "timestamp": "2026-10-30T00:00:01Z", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "git show HEAD:a.md"}},
                {"type": "tool_use", "id": "t2", "name": "Edit",
                 "input": {"file_path": "C:\\Users\\u\\.claude\\memory\\b.md", "old_string": "x", "new_string": "y"}},
                {"type": "tool_use", "id": "t3", "name": "Bash",
                 "input": {"command": f"git -C ~/.claude/memory show {self.revision}:rare.md"}},
                {"type": "tool_use", "id": "t4", "name": "Read",
                 "input": {"file_path": "C:\\Users\\u\\.claude\\memory\\projects\\p.md"}},
                {"type": "tool_use", "id": "shared", "name": "Read",
                 "input": {"file_path": "~/.agent-shared/memory/a.md"}}]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:02Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "alpha"},
                {"type": "tool_result", "tool_use_id": "t2", "content": "ok"},
                {"type": "tool_result", "tool_use_id": "t3", "is_error": True, "content": "fatal"},
                {"type": "tool_result", "tool_use_id": "t4", "content": "project"},
                {"type": "tool_result", "tool_use_id": "shared", "content": "alpha"}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual({path: row["retrieved"] for path, row in report["files"].items() if row["retrieved"]},
                         {"projects/p.md": 1, "a.md": 1})

    def test_quoted_lookup_paths_and_delivered_bodies_are_recognised(self):
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
            {"type": "assistant", "timestamp": "2026-10-30T00:00:01Z", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash",
                 "input": {"command": "bash ~/.agent-shared/hooks/inject-memory.sh ~/.claude/memory lookup 'sandbox'"}}]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:02Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1",
                 "content": '<retrieved-memory path="b.md">\n全文取得\nbravo\n</retrieved-memory>'}]}},
        ])
        self.write_jsonl(self.codex / "rollout.jsonl", [
            {"type": "response_item", "timestamp": "2026-10-30T00:00:00Z",
             "payload": {"type": "message", "role": "developer",
                         "content": [{"type": "input_text", "text": lookup_context(["a.md"])}]}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:01Z",
             "payload": {"type": "function_call", "name": "shell", "call_id": "c1",
                         "arguments": json.dumps({"command": 'bash ~/.agent-shared/hooks/inject-memory.sh ~/.codex/memory lookup "a.md"'})}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:02Z",
             "payload": {"type": "function_call_output", "call_id": "c1", "output": json.dumps(
                 {"output": '<retrieved-memory path="a.md">\nalpha\n</retrieved-memory>', "metadata": {"exit_code": 0}})}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["files"]["b.md"]["retrieved"], 1)
        self.assertEqual(report["files"]["a.md"]["retrieved"], 1)

    def codex_hook(self, timestamp="2026-10-30T00:00:00Z"):
        return [{"type": "event_msg", "timestamp": timestamp, "payload": {"type": "task_started"}},
                {"type": "response_item", "timestamp": timestamp,
                 "payload": {"type": "message", "role": "developer",
                             "content": [{"type": "input_text", "text": lookup_context(["a.md"])}]}}]

    def exec_call(self, call_id, command):
        return {"type": "response_item", "timestamp": "2026-10-30T00:00:01Z",
                "payload": {"type": "custom_tool_call", "name": "exec", "call_id": call_id,
                            "input": "text(await tools.exec_command({cmd:" + json.dumps(command) + "}));"}}

    def exec_output(self, call_id, exit_code, text=""):
        body = json.dumps({"chunk_id": "x", "exit_code": exit_code, "output": text})
        return {"type": "response_item", "timestamp": "2026-10-30T00:00:02Z",
                "payload": {"type": "custom_tool_call_output", "call_id": call_id,
                            "output": [{"type": "input_text", "text": "Script completed\n"},
                                       {"type": "input_text", "text": body}]}}

    def test_codex_counts_successful_reads_and_ignores_patches_and_failures(self):
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            self.exec_call("c1", f'git -C ~/.codex/memory show "{self.revision}:a.md"'),
            self.exec_output("c1", 0, "alpha"),
            self.exec_call("shared", f"git -C ~/.agent-shared/memory show {self.revision}:b.md"),
            self.exec_output("shared", 0, "bravo"),
            self.exec_call("c2", f"git -C ~/.codex/memory show {self.revision}:rare.md"),
            self.exec_output("c2", 128, "fatal"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:03Z",
             "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "c3",
                         "input": "*** Begin Patch\n*** Update File: C:/Users/u/.codex/memory/b.md\n*** End Patch"}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:04Z",
             "payload": {"type": "custom_tool_call_output", "call_id": "c3", "output": "Done"}},
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual({path: row["retrieved"] for path, row in report["files"].items() if row["retrieved"]},
                         {"a.md": 1, "b.md": 1})

    def test_codex_reads_without_a_clean_exit_status_are_not_retrievals(self):
        truncated = ("Warning: truncated output (original token count: 15447)\n\n"
                     + json.dumps({"chunk_id": "x", "exit_code": 1, "output": "alpha"}))
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            self.exec_call("c1", f"git -C ~/.codex/memory show {self.revision}:a.md"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:02Z",
             "payload": {"type": "custom_tool_call_output", "call_id": "c1",
                         "output": [{"type": "input_text", "text": truncated}]}},
            self.exec_call("c2", f"git -C ~/.codex/memory show {self.revision}:b.md"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:03Z",
             "payload": {"type": "custom_tool_call_output", "call_id": "c2",
                         "output": [{"type": "input_text", "text": "Script running with cell ID 1"}]}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:04Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c3",
                         "input": 'text(await tools.exec_command({cmd:"git -C ~/.codex/memory show HEAD:rare.md\\x20"}));'}},
            self.exec_output("c3", 0, "x"),
            # One script, a successful memory read and a failing command: which code is whose is unknown.
            {"type": "response_item", "timestamp": "2026-10-30T00:00:05Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c4",
                         "input": f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:a.md"}}));\n'
                                  'text(await tools.exec_command({cmd: "false"}));'}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:06Z",
             "payload": {"type": "custom_tool_call_output", "call_id": "c4",
                         "output": [{"type": "input_text", "text": "Script completed\n"},
                                    {"type": "input_text", "text": json.dumps({"chunk_id": "x", "exit_code": 0, "output": "alpha"})},
                                    {"type": "input_text", "text": json.dumps({"chunk_id": "y", "exit_code": 1, "output": ""})}]}},
            # The failing exit code belongs to the command after the read.
            self.exec_call("c5", f"git -C ~/.codex/memory show {self.revision}:b.md; false"),
            self.exec_output("c5", 1, "bravo"),
            # Only the failing call prints its result; the read's own code is not shown.
            {"type": "response_item", "timestamp": "2026-10-30T00:00:07Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c6",
                         "input": f'await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:a.md"}});\n'
                                  'text(await tools.exec_command({cmd: "false"}));'}},
            self.exec_output("c6", 1, ""),
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["retrieved_total"], 0)
        self.assertEqual(report["unknown_results"], 4)

    def test_only_memory_repository_commands_and_lookup_deliveries_count(self):
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
            {"type": "assistant", "timestamp": "2026-10-30T00:00:01Z", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash",
                 "input": {"command": "echo agent-memory; git -C ./other show HEAD:a.md"}},
                {"type": "tool_use", "id": "t2", "name": "Bash",
                 "input": {"command": 'echo "git -C ~/.claude/memory show HEAD:b.md"'}},
                {"type": "tool_use", "id": "t3", "name": "Bash",
                 "input": {"command": "bash ~/.agent-shared/hooks/inject-memory.sh ~/.claude/memory lookup 'rare.md'"}},
                {"type": "tool_use", "id": "t4", "name": "Read", "input": {"file_path": "C:/work/fixture.txt"}}]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:02Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "alpha"},
                {"type": "tool_result", "tool_use_id": "t2", "content": "git -C ~/.claude/memory show HEAD:b.md"},
                {"type": "tool_result", "tool_use_id": "t3", "content": "[記憶検索] 本文取得0件。既読の同一版: rare.md"},
                {"type": "tool_result", "tool_use_id": "t4",
                 "content": '<retrieved-memory path="projects/p.md">\nproject\n</retrieved-memory>'}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual(report["retrieved_total"], 0)

    def test_quoted_hook_output_in_an_answer_is_not_a_prompt(self):
        self.write_jsonl(self.codex / "rollout.jsonl", [
            {"type": "response_item", "timestamp": "2026-10-30T00:00:00Z",
             "payload": {"type": "message", "role": "assistant",
                         "content": [{"type": "output_text", "text": "注入はこうなる:\n" + lookup_context(["a.md"])}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["prompts"], 0)

    def test_reads_after_an_input_without_hook_output_are_not_credited_to_the_previous_input(self):
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "user", "turnOrigin": "human", "timestamp": "2026-10-30T00:00:00Z", "message": {"content": "first request"}},
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
            {"type": "user", "turnOrigin": "human", "timestamp": "2026-10-30T00:01:00Z", "message": {"content": "second request"}},
            {"type": "assistant", "timestamp": "2026-10-30T00:01:01Z", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash",
                 "input": {"command": f"git -C ~/.claude/memory show {self.revision}:a.md"}}]}},
            {"type": "user", "timestamp": "2026-10-30T00:01:02Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "alpha"}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual(report["prompts"], 1)
        self.assertEqual(report["prompts_with_retrieval"], 0)

    def test_notifications_inside_a_turn_do_not_end_the_input(self):
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "user", "turnOrigin": "human", "timestamp": "2026-10-30T00:00:00Z", "message": {"content": "request"}},
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:01Z",
             "message": {"content": "<task-notification>agent finished</task-notification>"}},
            {"type": "assistant", "timestamp": "2026-10-30T00:00:02Z", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash",
                 "input": {"command": f"git -C ~/.claude/memory show {self.revision}:a.md"}}]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:03Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "alpha"},
                {"type": "text", "text": "Tool loaded."}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual(report["files"]["a.md"]["retrieved"], 1)

    def test_shell_quoting_and_tool_output_text_do_not_change_reads(self):
        stdout_mentions_failure = json.dumps({"chunk_id": "x", "exit_code": 0, "output": 'example: {"exit_code":1}'})
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            self.exec_call("c1", 'echo "example; git -C ~/.codex/memory show HEAD:a.md"'),
            self.exec_output("c1", 0, "example"),
            self.exec_call("c2", f"git -C ~/.codex/memory show {self.revision}:b.md"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:03Z",
             "payload": {"type": "custom_tool_call_output", "call_id": "c2",
                         "output": [{"type": "input_text", "text": stdout_mentions_failure}]}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:04Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c3",
                         "input": f"text(await tools.exec_command({{cmd: 'git -C ~/.codex/memory show {self.revision}:rare.md'}}));"}},
            self.exec_output("c3", 0, "x"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:05Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c4",
                         "input": "text(await tools.exec_command({cmd: `git -C ~/.codex/memory show HEAD:${path}`}));"}},
            self.exec_output("c4", 0, "x"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:06Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c5",
                         "input": "text(await tools.exec_command({cmd: `rg ${pattern} src`}));"}},
            self.exec_output("c5", 0, "x"),
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual({path: row["retrieved"] for path, row in report["files"].items() if row["retrieved"]},
                         {"b.md": 1, "rare.md": 1})
        # c1 only prints the memory path and c4 builds it at run time; neither is a parsed read.
        self.assertEqual(report["unparsed_commands"], 2)

    def test_shell_reads_count_only_when_they_run(self):
        commands = {
            "t1": 'echo ";" git -C ~/.claude/memory show HEAD:rare.md',
            "t2": "true || git -C ~/.claude/memory show HEAD:rare.md",
            "t3": f"# 記憶を読む\ngit -C ~/.claude/memory show {self.revision}:a.md",
            "t4": f"git -C ~/.claude/memory \\\n  show {self.revision}:b.md",
            "t5": "true ||\n  git -C ~/.claude/memory show HEAD:rare.md",
            "t6": f"false && git -C ~/.claude/memory show {self.revision}:rare.md; true",
            "t7": 'printf "%s\\n" example\\;git -C ~/.claude/memory show HEAD:rare.md',
            "t8": "for p in rare; do git -C ~/.claude/memory show HEAD:$p.md; done",
            "t9": f"GIT_PAGER=cat git -C ~/.claude/memory show {self.revision}:rare.md",
            "t10": f"git -c core.quotepath=off -C ~/.claude/memory show {self.revision}:projects/p.md | head -5",
            "t11": "true || # fallback\n  git -C ~/.claude/memory show HEAD:rare.md",
            "t12": "if false; then\n  git -C ~/.claude/memory show HEAD:rare.md\nfi",
            "t13": "If ($false) { Write-Output skipped; git -C ~/.claude/memory show HEAD:rare.md }; Write-Output done",
            "t14": 'MEM=~/.claude/memory; git -C "$MEM" show HEAD:rare.md',
            "t15": "test -d x && git -C ~/.claude/memory show HEAD:rare.md || echo none",
            "t16": "cat ~/.claude/memory/rare.md",
            "t17": "Test-Path x || & git -C ~/.claude/memory show HEAD:rare.md",
            "t18": f"git -C ~/.claude/memory show {self.revision}:projects/p.md | Select-Object -First 5",
        }
        self.write_jsonl(self.claude / "session.jsonl", [
            {"type": "assistant", "timestamp": "2026-10-29T23:59:59Z", "message": {"content": [
                {"type": "tool_use", "id": "t0", "name": "Bash",
                 "input": {"command": "true || git -C ~/.claude/memory show HEAD:rare.md"}}]}},
            {"type": "attachment", "timestamp": "2026-10-30T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
            {"type": "assistant", "timestamp": "2026-10-30T00:00:01Z", "message": {"content": [
                {"type": "tool_use", "id": call, "name": "Bash", "input": {"command": command}}
                for call, command in commands.items()]}},
            {"type": "user", "timestamp": "2026-10-30T00:00:02Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": call, "content": "ok"} for call in commands]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual({path: row["retrieved"] for path, row in report["files"].items() if row["retrieved"]},
                         {"a.md": 1, "b.md": 1, "projects/p.md": 1})
        # Every memory show that is not a plain git command stays visible as unparsed, even t1.
        self.assertEqual(report["unparsed_commands"], 14)

    def test_codex_reads_follow_the_literal_command_and_the_wrapper_exit_code(self):
        lookup_stdout = ("Attempting to perform the InitializeDefaultDrives operation on the 'FileSystem' provider failed.\n"
                         + json.dumps({"hookSpecificOutput": {"additionalContext":
                                                              '<retrieved-memory path="b.md">\nbravo\n</retrieved-memory>'}}))
        self.write_jsonl(self.codex / "rollout.jsonl", self.codex_hook() + [
            {"type": "response_item", "timestamp": "2026-10-30T00:00:01Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c1",
                         "input": 'text(await tools.exec_command({cmd: "git -C ~/.codex/memory show HEAD:rare.md" + ".bak"}));'}},
            self.exec_output("c1", 0, "x"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:02Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c2",
                         "input": f"text(await tools.exec_command({{cmd: 'cd ~\\ngit -C ~/.codex/memory show {self.revision}:a.md'}}));"
                                  'text(await tools.exec_command({cmd: "git status" + " --short"}));'}},
            self.exec_output("c2", 0, "alpha"),
            self.exec_call("c3", "bash ~/.agent-shared/hooks/inject-memory.sh ~/.codex/memory lookup b.md"),
            self.exec_output("c3", 0, lookup_stdout),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:03Z",
             "payload": {"type": "function_call", "name": "shell", "call_id": "c4",
                         "arguments": json.dumps({"command": f"git -C ~/.codex/memory show {self.revision}:projects/p.md"})}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:04Z",
             "payload": {"type": "function_call_output", "call_id": "c4",
                         "output": 'Process exited with code 0\nOutput:\n{"chunk_id":"example","exit_code":1}'}},
            {"type": "response_item", "timestamp": "2026-10-30T00:00:05Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c5",
                         "input": 'const cmd = "git -C ~/.codex/memory show HEAD:rare.md";\ntext(await tools.exec_command({cmd}));'}},
            self.exec_output("c5", 0, "x"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:06Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c6",
                         "input": 'if (false) { text(await tools.exec_command({cmd: "git -C ~/.codex/memory show HEAD:rare.md"})); }'
                                  'text(await tools.exec_command({cmd: "echo ok"}));'}},
            self.exec_output("c6", 0, "ok"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:07Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c7",
                         "input": 'const x = `${false && await tools.exec_command({cmd: "git -C ~/.codex/memory show HEAD:rare.md"})}`;\n'
                                  'text(await tools.exec_command({cmd: "echo ok"}));'}},
            self.exec_output("c7", 0, "ok"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:09Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c9",
                         "input": 'text(await tools.exec_command({cmd: "echo hi"}));\n'
                                  f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:rare.md"}}));'}},
            self.exec_output("c9", 0, "x"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:10Z",
             "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c10",
                         "input": 'text(await tools.exec_command({cmd: "echo a"}));\nexit();\n'
                                  f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md"}}));'}},
            self.exec_output("c10", 0, "a"),
            self.exec_call("c8", f"git -C ~/.codex/memory show {self.revision}:rare.md"),
            {"type": "response_item", "timestamp": "2026-10-30T00:00:08Z",
             "payload": {"type": "custom_tool_call_output", "call_id": "c8",
                         "output": [{"type": "input_text", "text": "Script failed\nWall time 1.0 seconds\nOutput:\n"},
                                    {"type": "input_text", "text": json.dumps({"chunk_id": "x", "exit_code": 0, "output": "x"})}]}},
        ])

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual({path: row["retrieved"] for path, row in report["files"].items() if row["retrieved"]},
                         {"a.md": 1, "b.md": 1, "projects/p.md": 1, "rare.md": 1})
        # c1, the expression call in the memory script c2 (its value is unknown), c5, c6, c7 and
        # the read after exit() in c10.
        self.assertEqual(report["unparsed_commands"], 6)
        # A script that did not complete does not show which reads ran.
        self.assertEqual(report["unknown_results"], 1)

    def test_codex_reads_whose_run_or_directory_is_uncertain_are_unparsed(self):
        scripts = {
            # exit() inside an expression may end the script before the read.
            "e1": 'text(await tools.exec_command({cmd: "echo a"}));\nok && exit();\n'
                  f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md"}}));',
            "e2": 'text(await tools.exec_command({cmd: "echo a"}));\ntext(`${ok || exit()}`);\n'
                  f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md"}}));',
            "e3": 'text(await tools.exec_command({cmd: "echo a"}));\n`${exit()}`;\n'
                  f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md"}}));',
            "e4": 'text(await tools.exec_command({cmd: "echo a"}));\nglobalThis.exit();\n'
                  f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md"}}));',
            # A workdir that is not one whole literal leaves the directory unknown.
            "w1": 'text(await tools.exec_command({cmd: "git show HEAD:CORE.md", workdir: "C:/work/" + "agent-memory"}));',
            "w2": 'text(await tools.exec_command({cmd: "git show HEAD:CORE.md", workdir: memoryDir}));',
            "w3": 'text(await tools.exec_command({...options, cmd: "git show HEAD:CORE.md"}));',
            # A later spread may replace cmd or workdir.
            "w4": f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md", workdir: "C:/work", ...options}}));',
            "w5": f'text(await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:CORE.md", extra: {{}}, ...options}}));',
        }
        records = self.codex_hook()
        for call, script in scripts.items():
            records += [{"type": "response_item", "timestamp": "2026-10-30T00:00:01Z",
                         "payload": {"type": "custom_tool_call", "name": "exec", "call_id": call, "input": script}},
                        self.exec_output(call, 0, "x")]
        # A write_stdin result in the same script may own the failing code.
        records += [{"type": "response_item", "timestamp": "2026-10-30T00:00:02Z",
                     "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "s1",
                                 "input": f'const r = await tools.exec_command({{cmd: "git -C ~/.codex/memory show {self.revision}:a.md"}});\n'
                                          'text(await tools.write_stdin({session_id: 1, chars: ""}));'}},
                    self.exec_output("s1", 1, "")]
        self.write_jsonl(self.codex / "rollout.jsonl", records)
        # A transcript that cannot be read is reported instead of stopping the report.
        (self.claude / "unreadable.jsonl").mkdir()

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["retrieved_total"], 0)
        self.assertEqual(report["unparsed_commands"], 9)
        self.assertEqual(report["unknown_results"], 1)
        self.assertEqual(report["unreadable_transcripts"], 1)

    def test_compressed_codex_transcripts_are_read(self):
        records = self.codex_hook() + [self.exec_call("c1", f"git -C ~/.codex/memory show {self.revision}:a.md"),
                                       self.exec_output("c1", 0, "alpha")]
        text = "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n"
        if usage.zstd is None:
            self.skipTest("compression.zstd is not available")
        (self.codex / "rollout.jsonl.zst").write_bytes(usage.zstd.compress(text.encode("utf-8")))

        report = usage.build_report(self.documents, self.revision, [], [str(self.codex)], "2026-10-01")

        self.assertEqual(report["files"]["a.md"]["retrieved"], 1)

    def test_records_before_the_period_are_ignored(self):
        self.write_jsonl(self.claude / "old.jsonl", [
            {"type": "attachment", "timestamp": "2026-09-01T00:00:00Z",
             "attachment": {"type": "hook_additional_context", "hookEvent": "UserPromptSubmit",
                            "content": [lookup_context(["a.md"])]}},
        ])

        report = usage.build_report(self.documents, self.revision, [str(self.claude)], [], "2026-10-01")

        self.assertEqual(report["prompts"], 0)


if __name__ == "__main__":
    unittest.main()
