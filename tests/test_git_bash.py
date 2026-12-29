# test-os: windows
# Windows だけにある、PATH で先に見つかる WSL の bash.exe を避ける処理を確かめる。
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SHARED = Path(__file__).resolve().parents[1] / "agent-shared"
sys.path.insert(0, str(SHARED / "hooks/lib"))


# PATH を差し替えた後に読み込み、読み込み時に bash を選ぶ実装も確かめる。
def load(path):
    spec = importlib.util.spec_from_file_location(path.stem.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class GitBashTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        # WSL の bash.exe の代わりに、引数を渡すと失敗する whoami.exe を PATH の先頭に置く。
        shutil.copy(Path(os.environ["SYSTEMROOT"], "System32/whoami.exe"), self.tmp / "bash.exe")
        environment = patch.dict(os.environ, PATH=f"{self.tmp}{os.pathsep}{os.environ['PATH']}",
                                 AGENT_MEMORY_DIR=str(self.tmp))
        environment.start()
        self.addCleanup(environment.stop)

    def test_memory_location_is_resolved_with_git_bash(self):
        snapshot = load(SHARED / "hooks/lib/memory_snapshot.py")
        with patch.object(snapshot.personal, "active", return_value=False):
            self.assertTrue(os.path.samefile(snapshot.resolve_repo(), self.tmp))

    def test_shell_syntax_is_checked_with_git_bash(self):
        resolver = load(SHARED / "bin/resolve-skill-source.py")
        script = self.tmp / "ok.sh"
        script.write_text("echo ok\n", encoding="utf-8", newline="\n")
        resolver.validate(self.tmp, ["ok.sh"], [])
        script.write_text("if\n", encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(ValueError, "Syntax validation failed: ok.sh"):
            resolver.validate(self.tmp, ["ok.sh"], [])


if __name__ == "__main__":
    unittest.main()
