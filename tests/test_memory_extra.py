import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'agent-shared/bin'))


class AdditionalRecords(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_explicit_utterances_tool_calls_and_results_without_thinking(self):
        path = self.root / 'transcript_full.jsonl'
        rows = [
            dict(type='USER_INPUT', content='入力'),
            dict(type='PLANNER_RESPONSE', thinking='hidden', content='返答',
                 tool_calls=[dict(name='read', args={'file': 'a'})]),
            dict(type='GENERIC', content='結果'),
            dict(type='SYSTEM_MESSAGE', content='hidden'),
        ]
        path.write_text(''.join(json.dumps(dict(row, step_index=i, created_at='2026-01-01T00:00:00Z')) + '\n' for i, row in enumerate(rows)))
        import memory_extra
        records = list(memory_extra.antigravity(path, 'agy/demo', 'demo', 1))
        self.assertEqual([r['kind'] for r in records], ['user', 'assistant', 'tool', 'tool'])
        self.assertNotIn('hidden', str(records))
        self.assertIn('read', records[2]['body'])
        self.assertEqual(records[3]['body'], '結果')
        self.assertEqual(len({r['id'] for r in records}), 4)
        with path.open('a') as stream:
            print(json.dumps(dict(type="GENERIC", step_index=4, created_at="2027-01-01T00:00:00Z", content="later")), file=stream)
        self.assertEqual(list(memory_extra.antigravity(path, 'agy/demo', 'demo', 1780000000)), [])

    def test_opencode_retains_output_versions(self):
        path = self.root / 'opencode.db'
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.executescript("""
          CREATE TABLE session_v2(id, directory, time_created, parent_id, fork_session_id);
          CREATE TABLE session_message(id, session_id, type, time_created, data);
          CREATE TABLE session_part(message_id, session_id, ordinal, type, time_created, data);
          INSERT INTO session_v2 VALUES ('s','/work',2000,NULL,NULL),('old','/work',0,NULL,NULL),('child','/work',3000,'old',NULL);
          INSERT INTO session_message VALUES ('late','old','user',3000,'{"text":"past"}');
          INSERT INTO session_message VALUES ('child','child','user',3000,'{"text":"prior child"}');
          INSERT INTO session_message VALUES ('u','s','user',0,'{"text":"question"}');
          INSERT INTO session_part VALUES ('a','s',0,'reasoning',0,'{"text":"hidden"}');
          INSERT INTO session_part VALUES ('a','s',1,'text',0,'{"text":"answer"}');
          INSERT INTO session_part VALUES ('a','s',2,'tool',0,'{"name":"run","state":{"input":{"arg":"abc"},"content":[{"text":"result"}]}}');
        """)
        import memory_extra
        def load():
            return list(memory_extra.opencode(path, 'opencode', lambda cwd: 'demo', 1))
        from unittest.mock import patch
        with patch.object(Path, "home", return_value=self.root), patch.dict(os.environ, XDG_DATA_HOME=str(self.root / "data")):
            target = self.root / "data/opencode/opencode.db"
            target.parent.mkdir(parents=True)
            target.hardlink_to(path)
            self.assertEqual(list(memory_extra.sessions(1)), [("s", Path("/work"), 2, None)])
        records = load()
        self.assertEqual([r['kind'] for r in records], ['user', 'assistant', 'tool'])
        self.assertNotIn('hidden', str(records))
        self.assertIn('result', records[2]['body'])
        self.assertIn('abc', records[2]['body'])
        self.assertEqual(load(), records)
        with db:
            db.execute("UPDATE session_part SET data = ? WHERE type = 'text'", (json.dumps({'text': 'updated'}),))
        self.assertNotEqual(load()[1]['id'], records[1]['id'])


if __name__ == '__main__':
    unittest.main()
