import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Hooks(unittest.TestCase):
    def test_shared_dependencies(self):
        for path in (ROOT / 'agent-shared/hooks').rglob('*'):
            if path.suffix in ('.sh', '.py') and '.test.' not in path.name:
                with self.subTest(path=path):
                    self.assertNotRegex(path.read_text(), r'\.\./\.\./[^/\s]+/hooks/')

    def test_product_lifecycle(self):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            for file in ['agent-shared/hooks.json', 'agent-shared/bin/check-agent-hooks.py',
                         'claude/settings.json', 'claude/hooks/capabilities.json']:
                (root / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / file, root / file)
            shutil.copytree(ROOT / 'agent-shared/hooks', root / 'agent-shared/hooks')
            shutil.copytree(ROOT / 'claude/hooks/lib', root / 'claude/hooks/lib')

            def check(ok):
                result = subprocess.run(['python3', 'agent-shared/bin/check-agent-hooks.py'],
                                        cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)

            check(True)
            extra = root / 'extra'
            shutil.copytree(root / 'claude', extra)
            check(False)
            for file in (extra / "settings.json", extra / "hooks/capabilities.json"):
                file.write_text(file.read_text().replace("~/.claude/", "~/.extra/"))
            check(True)
            shared = root / "agent-shared/hooks/skill-check-note.sh"
            original = shared.read_text()
            for home in (".claude", ".codex", ".gemini/config", ".config/opencode"):
                with self.subTest(home=home):
                    shared.write_text(original + f'bash "$HOME/{home}/hooks/script.sh"\n')
                    check(False)
            definition = extra / "hooks/capabilities.json"
            content = definition.read_text()
            shared.write_text(original)
            definition.write_text(json.dumps({**json.loads(content), "home":".claude"}))
            check(False)
            definition.write_text(content)
            config = extra / 'settings.json'
            saved = json.loads(config.read_text())
            hooks = saved['hooks']['Stop']
            hooks.append(hooks[0])
            config.write_text(json.dumps(saved))
            check(False)
            hooks.clear()
            config.write_text(json.dumps(saved))
            check(False)
            shutil.rmtree(extra)
            check(True)
            catalog = root / 'agent-shared/hooks.json'
            catalog.write_text(json.dumps({**json.loads(catalog.read_text()), 'new': 'inject-memory.sh'}))
            check(False)


if __name__ == '__main__':
    unittest.main()
