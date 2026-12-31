# test-os: windows
# Windows の PowerShell プロファイルから呼ぶコマンドの引数を .cmd で記録する。
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


profile = Path(__file__).resolve().parents[1] / "PowerShell/Microsoft.PowerShell_profile.ps1"
with tempfile.TemporaryDirectory() as directory:
    bin_dir = Path(directory, ".agent-shared/bin")
    bin_dir.mkdir(parents=True)
    shutil.copy(profile.parents[1] / "agent-shared/bin/git-bash.ps1", bin_dir)
    Path(directory, "codex.cmd").write_text("@echo %*\n", encoding="ascii")
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", """
        $ErrorActionPreference = 'Stop'
        . $env:CODEX_TEST_PROFILE
        if ((Split-Path -Leaf $env:CLAUDE_CODE_GIT_BASH_PATH) -ne 'bash.exe') { throw 'Expected console Bash' }
        & $env:CLAUDE_CODE_GIT_BASH_PATH --noprofile --norc -c 'test -n "$BASH_VERSION" && echo ok'
        $env:PATH = $PWD.Path
        & 'codex' '--no-daemon'
        codex resume --last
        codex '--' '--no-daemon'
        """],
        cwd=directory, env={**os.environ, "USERPROFILE": directory, "HOME": directory,
                            "CODEX_TEST_PROFILE": str(profile), "CLAUDE_CODE_GIT_BASH_PATH": ""},
        capture_output=True, text=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "ok",
        "--no-daemon",
        "--no-daemon resume --last",
        "--no-daemon -- --no-daemon",
    ], result.stdout
