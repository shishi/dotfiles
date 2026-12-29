import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location("run_all", Path(__file__).with_name("run-all.py"))
run_all = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run_all)


class RunAllTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)

    def add(self, name, text="exit 0\n"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", self.root, "add", name], check=True, stderr=subprocess.DEVNULL)

    def test_unregistered_tests_run_on_every_system(self):
        for name in ("tests/a.sh", "hooks/b.test.sh"):
            self.add(name)
        self.add("tests/data/c.sh")
        self.add("bin/d.sh")
        for system in ("windows", "macos", "linux"):
            self.assertEqual(run_all.plan(self.root, system), (["hooks/b.test.sh", "tests/a.sh"], []))

    def test_new_files_run_before_they_are_staged(self):
        (self.root / "tests").mkdir()
        (self.root / "tests/a.sh").write_text("exit 0\n")
        self.assertEqual(run_all.plan(self.root, "linux")[0], ["tests/a.sh"])

    def test_declared_exceptions_do_not_run(self):
        self.add("tests/os.sh", "#!/bin/sh\n# test-os: macos linux\n")
        self.add("tests/hand.mjs", "// test-manual: 実機が要る\n")
        self.add("tests/helper.sh", "# test-support: os.sh が読み込む\n")
        self.assertEqual(run_all.plan(self.root, "linux")[0], ["tests/os.sh"])
        run, skip = run_all.plan(self.root, "windows")
        self.assertEqual((run, [name for name, _ in skip]), ([], ["tests/hand.mjs", "tests/os.sh"]))

    def test_invalid_declarations_stop_the_run(self):
        for text in ("# test-os: window\n", "# test-os: windows macos linux\n", "# test-manual:\n",
                     "# test-skip: 理由\n", "# test-os: linux\n# test-manual: 理由\n"):
            with self.subTest(text=text):
                self.add("tests/a.sh", text)
                with self.assertRaises(run_all.Invalid):
                    run_all.plan(self.root, "linux")

    def test_unknown_file_types_stop_the_run(self):
        self.add("tests/a.rb", "exit 0\n")
        with self.assertRaises(run_all.Invalid):
            run_all.plan(self.root, "linux")

    def test_result_comes_from_the_exit_code(self):
        self.add("tests/a.sh", "echo hi; exit 3\n")
        self.add("tests/b.py", "import os, pathlib; assert pathlib.Path.home() == pathlib.Path(os.environ['HOME'])\n")
        code, _, output = run_all.execute(self.root, "tests/a.sh")
        self.assertEqual((code, output.strip()), (3, "hi"))
        self.assertEqual(run_all.execute(self.root, "tests/b.py")[0], 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows PowerShell の保存先を確かめる")
    def test_powershell_does_not_write_into_the_repository(self):
        # 保存先が空だと、Windows PowerShell は作業フォルダーへキャッシュを書く。
        self.add("tests/a.sh", "powershell.exe -NoProfile -Command '[Environment]::GetFolderPath(\"LocalApplicationData\")'\n")
        self.assertIn("AppData\\Local", run_all.execute(self.root, "tests/a.sh")[2])


if __name__ == "__main__":
    unittest.main()
