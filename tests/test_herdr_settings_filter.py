import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
FILTER = Path("herdr-app/settings-filter.py")
SETTINGS = Path("herdr-app/settings.windows.json")
SHARED = b'{\n  "font": "Gothic",\n  "zoom": 1.0,\n  "sounds": {"enabled": false}\n}\n'


class HerdrSettingsFilterTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.temp = temporary.name
        self.repo = Path(self.temp) / "repo with spaces"
        self.repo.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_COUNT="0", GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgSign", "false")
        (self.repo / FILTER).parent.mkdir()
        shutil.copyfile(REPO / FILTER, self.repo / FILTER)
        driver = f"{shlex.quote(Path(sys.executable).as_posix())} {FILTER.as_posix()}"
        self.git("config", "filter.herdr-settings.clean", f"{driver} clean %f")
        self.git("config", "filter.herdr-settings.smudge", f"{driver} smudge %f")
        self.git("config", "filter.herdr-settings.required", "true")
        self.settings = self.repo / SETTINGS
        self.settings.write_bytes(SHARED)
        (self.repo / ".gitattributes").write_text(
            "herdr-app/settings.*.json filter=herdr-settings text eol=lf\n", encoding="utf-8",
        )
        self.git("add", ".")
        self.git("commit", "-qm", "Shared settings")

    def git(self, *args, data=None, repo=None):
        result = subprocess.run(
            ["git", *args], cwd=repo or self.repo, env=self.env,
            input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout

    def write(self, settings):
        self.settings.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")

    def stage(self):
        self.git("add", SETTINGS.as_posix())
        return self.git("show", ":" + SETTINGS.as_posix())

    def test_git_preserves_shared_settings_and_keeps_device_values_local(self):
        settings = {
            "sounds": {"enabled": False, "done": "done.wav", "blocked": "blocked.wav"},
            "wsl": "local", "worktrees": {"path": "local"}, "core": {"host": "local"},
            "font": "明朝", "zoom": 1,
        }
        self.write(settings)
        self.assertEqual(json.loads(self.stage()), {
            "font": "明朝", "zoom": 1, "sounds": {"enabled": False},
        })
        self.git("commit", "-qm", "Shared font")
        self.settings.unlink()
        self.git("restore", SETTINGS.as_posix())
        self.assertEqual(json.loads(self.settings.read_bytes()), settings)
        self.assertEqual(self.git("status", "--porcelain"), b"")

    def test_git_keeps_original_json_with_no_device_values(self):
        original = b'{"zoom":1.0,  "sounds": {}}\n'
        self.settings.write_bytes(original)
        self.assertEqual(self.stage(), original)

    def test_non_worktree_input_and_other_worktrees_leave_saved_values_intact(self):
        data = {"font": "Gothic", "zoom": 1, "sounds": {"enabled": False}, "wsl": "actual"}
        self.write(data)
        self.stage()
        self.git("hash-object", "--stdin", "--path=" + SETTINGS.as_posix(),
                 data=b'{"wsl": "hypothetical"}')
        self.git("cat-file", "--filters", ":" + SETTINGS.as_posix())
        other = Path(self.temp) / "linked checkout"
        self.git("worktree", "add", "-q", "--detach", str(other))
        self.assertEqual(json.loads((other / SETTINGS).read_bytes()), json.loads(SHARED))
        (other / SETTINGS).write_bytes(b'{"wsl": "other"}\n')
        self.git("add", SETTINGS.as_posix(), repo=other)
        self.settings.unlink()
        self.git("restore", SETTINGS.as_posix())
        self.assertEqual(json.loads(self.settings.read_bytes()), data)

    def test_git_restores_shared_settings_after_device_values_are_removed(self):
        self.write({"sounds": {"done": "local.wav"}, "core": "local"})
        self.assertEqual(json.loads(self.stage()), {})
        self.write({})
        self.stage()
        self.settings.unlink()
        self.git("restore", SETTINGS.as_posix())
        self.assertEqual(json.loads(self.settings.read_bytes()), {})


if __name__ == "__main__":
    unittest.main()
