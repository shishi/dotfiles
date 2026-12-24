from compression import zstd
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent-shared/bin"))
from memory_sources import read


class MemorySourcesTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "source.jsonl"

    def rows(self, format="codex", path=None):
        return list(read(path or self.path, "project", "source-id", format))

    def write(self, records):
        self.path.write_text("\n".join(json.dumps(record) for record in records), encoding="utf-8")

    def test_codex_uses_original_item_position_and_filters_automatic_context(self):
        self.write([
            {"type": "response_item", "timestamp": "2026-01-02T12:00:00+09:00", "payload": {
                "type": "message", "role": "user", "content": [
                    {"type": "input_text", "text": "Keep this\n"},
                    {"type": "input_text", "text": "Attached skill instructions"},
                    {"type": "input_text", "text": "User goal"},
                    {"type": "input_text", "text": "Unclear provenance"},
                ],
                "internal_chat_message_metadata_passthrough": {
                    "content_item_kinds": ["user.text", "skills.selected_skill_instructions", "user.goal", "user.text"],
                    "content_item_metadata": [{"provenance": {"type": kind}} for kind in ("user", "skills", "harness", "harness")],
                },
            }},
            {"type": "response_item", "payload": {"type": "message", "role": "developer",
             "content": [{"type": "input_text", "text": "Hook context"}]}},
            {"type": "response_item", "payload": {"type": "reasoning", "summary": ["Hidden reasoning"]}},
            {"type": "response_item", "payload": {"type": "message", "role": "assistant",
             "content": [{"type": "output_text", "text": "Answer"}]}},
        ])
        rows = self.rows()
        self.assertEqual([(row["kind"], row["source"], row["body"]) for row in rows], [
            ("user", "source-id:1:1", "Keep this\n"),
            ("user", "source-id:1:3", "User goal"),
            ("unknown", "source-id:1:4", "Unclear provenance"),
            ("assistant", "source-id:4:1", "Answer"),
        ])
        self.assertEqual(rows[0]["time"], "2026-01-02T03:00:00.000000+00:00")
        self.assertEqual(rows[-1]["time"], "")
        self.assertEqual({key: rows[0][key] for key in ("project", "key", "parents")},
                         {"project": "project", "key": "", "parents": []})

    def test_claude_retains_tool_traffic_and_unknown_blocks_without_private_thinking(self):
        tool_call = {"type": "tool_use", "id": "call", "name": "Read", "input": {"path": "example.md"}}
        tool_result = {"type": "tool_result", "tool_use_id": "call", "content": "result"}
        unknown = {"type": "future_block", "value": "retained"}
        self.write([
            {"type": "user", "message": {"content": "質問"}},
            {"type": "assistant", "message": {"content": [
                {"type": "thinking", "thinking": "private"}, tool_call,
                {"type": "text", "text": "回答"}, unknown,
            ]}},
            {"type": "user", "message": {"content": [tool_result]}},
            {"type": "user", "isMeta": True, "message": {"content": "Attached instructions"}},
            {"type": "user", "origin": {"kind": "system"}, "message": {"content": "Generated prompt"}},
            {"type": "api-request-blob", "message": {"content": "API state"}},
        ])
        rows = self.rows("claude")
        self.assertEqual([row["kind"] for row in rows], ["user", "tool", "assistant", "unknown", "tool"])
        self.assertEqual([row["body"] for row in (rows[0], rows[2])], ["質問", "回答"])
        self.assertEqual([json.loads(rows[n]["body"]) for n in (1, 3, 4)], [tool_call, unknown, tool_result])
        self.assertEqual([row["source"] for row in rows], [f"source-id:{n}" for n in ("1:1", "2:2", "2:3", "2:4", "3:1")])

    def test_codex_preserves_tool_inputs_outputs_and_unclassified_records(self):
        payloads = [
            {"type": "function_call", "name": "exec", "call_id": "id", "arguments": '{"cmd":"pwd"}'},
            {"type": "function_call_output", "call_id": "id", "output": {"analysis": "tool data\n"}},
        ]
        future = {"type": "event_msg", "payload": {"type": "future", "body": "retained"}}
        self.write([{"type": "response_item", "payload": payload} for payload in payloads] + [future])
        rows = self.rows()
        self.assertEqual([row["kind"] for row in rows], ["tool", "tool", "unknown"])
        self.assertEqual([json.loads(row["body"]) for row in rows], [*payloads, future])

    def test_codex_legacy_automatic_context_does_not_appear_as_user_text(self):
        self.write([{"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
            {"type": "input_text", "text": "<environment_context>\nHarness details\n</environment_context>"},
            {"type": "input_text", "text": "# AGENTS.md instructions for a project\n\n<INSTRUCTIONS>\nRules\n</INSTRUCTIONS>"},
            {"type": "input_text", "text": "A real question about AGENTS.md"},
        ]}}])
        self.assertEqual([(row["kind"], row["source"]) for row in self.rows()], [
            ("unknown", "source-id:1:1"), ("unknown", "source-id:1:2"), ("user", "source-id:1:3"),
        ])

    def test_id_distinguishes_projects_and_transcript_formats(self):
        self.write([{"type": "future", "data": "unknown"}])
        codex, = self.rows()
        claude, = self.rows("claude")
        another_project, = read(self.path, "another-project", "source-id", "codex")
        self.assertEqual(len({codex["id"], claude["id"], another_project["id"]}), 3)

    def test_codex_legacy_turn_metadata_preserves_root_user_and_does_not_attribute_worker_input(self):
        def message(text):
            return {"type": "response_item", "payload": {"type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": text}],
                    "internal_chat_message_metadata_passthrough": {"create_time": 1, "turn_id": "turn"}}}

        self.write([
            {"type": "session_meta", "payload": {"source": "vscode", "thread_source": "user"}},
            message("A real question"),
            {"type": "session_meta", "payload": {"source": {"subagent": {}}, "thread_source": "subagent"}},
            message("Worker input"),
        ])
        self.assertEqual([(row["kind"], row["body"]) for row in self.rows()], [
            ("user", "A real question"), ("unknown", "Worker input"),
        ])

    def test_worker_input_is_not_a_personal_instruction(self):
        self.write([{"isSidechain": True, "type": "user", "message": {"content": "job"}}])
        self.assertEqual(self.rows("claude")[0]["kind"], "unknown")

    def test_unknown_wrappers_keep_public_data_without_nested_private_content(self):
        self.write([
            {"type": "future", "data": [{"type": "thinking", "thinking": "private"}, "public"]},
            {"type": "assistant", "message": {"role": "assistant", "channel": "analysis", "content": "private"}},
        ])
        rows = self.rows("claude")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["kind"], "unknown")
        self.assertEqual(json.loads(row["body"]), {"type": "future", "data": ["public"]})

    def test_zstd_and_plain_transcript_have_the_same_identity_after_append(self):
        original = {"type": "user", "message": {"content": "original"}}
        following = {"type": "user", "message": {"content": "following"}}
        self.write([original])
        rows = self.rows("claude")
        self.assertEqual(len(rows), 1)
        self.write([original, following])
        compressed = self.path.with_suffix(".jsonl.zst")
        compressed.write_bytes(zstd.compress(self.path.read_bytes()))
        extended = self.rows("claude", compressed)
        self.assertEqual(extended[:1], rows)
        self.assertEqual(extended[-1]["body"], "following")
        self.assertNotEqual(extended[0]["id"], extended[1]["id"])

    def test_rewritten_transcript_position_retains_id_for_collision_detection(self):
        self.write([{"type": "user", "message": {"content": "original"}}])
        rows = self.rows("claude")
        self.assertEqual(len(rows), 1)
        previous = rows[0]
        self.write([{"type": "user", "message": {"content": "changed"}}])
        changed = self.rows("claude")[0]
        self.assertEqual(changed["id"], previous["id"])
        self.assertNotEqual(changed["body"], previous["body"])

    def test_note_updates_have_distinct_ids_and_preserve_exact_bytes(self):
        for extension in (".md", ".tsv"):
            with self.subTest(extension=extension):
                self.path = self.path.with_suffix(extension)
                self.path.write_bytes("見出し\t値\r\n".encode())
                original = self.rows("note")
                self.assertEqual(len(original), 1)
                self.assertEqual(original[0]["body"], "見出し\t値\r\n")
                self.assertEqual(original[0]["source"], "source-id")
                self.assertEqual(self.rows("note"), original)
                self.path.write_bytes("見出し\t更新".encode())
                self.assertNotEqual(self.rows("note")[0]["id"], original[0]["id"])

    def test_incomplete_and_invalid_transcript_errors_do_not_include_input(self):
        for line, pattern in ((b'{"hidden text"', "末尾の 1 行目"), (b'{"hidden text"\n', "1 行目")):
            with self.subTest(line=line):
                self.path.write_bytes(line)
                with self.assertRaisesRegex(ValueError, pattern) as raised:
                    self.rows()
                self.assertNotIn("hidden text", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
