# test-os: windows
# Codex の Windows 用フックを Windows PowerShell 5.1 と PowerShell 7 で実行する。
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SHELLS = ("powershell.exe", "pwsh.exe")


class TestWindowsHooks(unittest.TestCase):
    def setUp(self):
        test_dir = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="codex hook test ")))
        self.home = test_dir / "profile home"
        self.bash_home = test_dir / "bash home"
        shared = self.home / ".agent-shared"
        (shared / "bin").mkdir(parents=True)
        self.hooks_dir = self.bash_home / ".agent-shared/hooks"
        self.hooks_dir.mkdir(parents=True)
        shutil.copyfile(ROOT / "agent-shared/bin/git-bash.ps1", shared / "bin/git-bash.ps1")
        self.env = {
            **os.environ,
            "HOME": self.bash_home.as_posix(),
            "USERPROFILE": str(self.home),
            "PATH": os.pathsep.join([os.path.join(os.environ["SystemRoot"], "System32"), os.environ["PATH"]]),
        }

    def run_shell(self, shell, option, command, payload=b""):
        return subprocess.run(
            [shell, "-NoProfile", option, command],
            input=payload, capture_output=True, env=self.env, timeout=20,
        )

    def test_registered_commands_keep_the_hook_protocol(self):
        hooks = json.loads((ROOT / "codex/hooks.json").read_text(encoding="utf-8"))["hooks"]
        payload = '{"prompt":"日本語の入力"}\n'.encode("utf-8")
        resolved = self.run_shell(
            SHELLS[0],
            "-Command",
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            "& (Join-Path $HOME '.agent-shared/bin/git-bash.ps1') -Resolve",
        )
        resolved.check_returncode()
        bash = resolved.stdout.decode("utf-8").strip()
        for event, groups in hooks.items():
            for group in groups:
                for hook in group["hooks"]:
                    _, script_path, *arguments = shlex.split(hook["command"])
                    name = Path(script_path).name
                    (self.hooks_dir / name).write_text(
                        """printf '%s\\0' "${0##*/}"
for arg do
    case "$arg" in
        */.codex/memory) printf '%s\\0' "$(cygpath -am "$arg")" ;;
        *) printf '%s\\0' "$arg" ;;
    esac
done
cat
printf '%s\\n' 'test hook' >&2
exit 2
""",
                        encoding="utf-8", newline="\n",
                    )
                    arguments = [arg.replace("~/", self.bash_home.as_posix() + "/", 1)
                                 if arg.startswith("~/") else arg for arg in arguments]
                    expected = "\0".join([name, *arguments, ""]).encode("utf-8") + payload
                    direct = subprocess.run(
                        [bash, "-c", hook["command"]],
                        input=payload, capture_output=True, env=self.env, timeout=20,
                    )
                    self.assertEqual(direct.returncode, 2)
                    self.assertEqual(direct.stdout, expected)
                    self.assertEqual(direct.stderr, b"test hook\n")
                    for shell in SHELLS:
                        with self.subTest(event=event, matcher=group.get("matcher"), hook=name, shell=shell):
                            result = self.run_shell(shell, "-Command", hook["commandWindows"], payload)
                            self.assertEqual(result.returncode, direct.returncode)
                            self.assertEqual(result.stdout, direct.stdout)
                            self.assertEqual(result.stderr, direct.stderr)

    def test_launcher_preserves_quoted_and_empty_arguments(self):
        script = self.home / "test arguments.ps1"
        script.write_text(
            """& (Join-Path $HOME '.agent-shared/bin/git-bash.ps1') -c 'printf "%s\\0" "$@"' arg0 '' 'a b' '"quoted"' 'escape\\"' 'end\\'
exit $LASTEXITCODE
""",
            encoding="ascii", newline="\n",
        )
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_shell(shell, "-File", str(script))
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout.split(b"\0"), [b"", b"a b", b'"quoted"', b'escape\\"', b"end\\", b""])
                self.assertEqual(result.stderr, b"")

    def test_launcher_participates_in_the_powershell_pipeline(self):
        script = self.home / "test pipeline.ps1"
        script.write_text(
            """$out = 'pipeline input' | & (Join-Path $HOME '.agent-shared/bin/git-bash.ps1') -c 'cat'
[Console]::Write($out)
exit $LASTEXITCODE
""",
            encoding="ascii", newline="\n",
        )
        for shell in SHELLS:
            with self.subTest(shell=shell):
                result = self.run_shell(shell, "-File", str(script))
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b"pipeline input")
                self.assertEqual(result.stderr, b"")


if __name__ == "__main__":
    unittest.main()
