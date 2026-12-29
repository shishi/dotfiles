# test-os: windows
# Windows の PowerShell プロファイルから呼ぶコマンドの引数を .cmd で記録する。
import os
from pathlib import Path
import subprocess
import tempfile


profile = Path(__file__).resolve().parents[1] / "PowerShell/Microsoft.PowerShell_profile.ps1"
with tempfile.TemporaryDirectory() as directory:
    Path(directory, "codex.cmd").write_text("@echo %*\n", encoding="ascii")
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", """
        $ErrorActionPreference = 'Stop'
        . $env:CODEX_TEST_PROFILE
        $env:PATH = $PWD.Path
        & 'codex' '--no-daemon'
        codex resume --last
        codex '--' '--no-daemon'
        """],
        cwd=directory, env={**os.environ, "CODEX_TEST_PROFILE": str(profile)},
        check=True, capture_output=True, text=True,
    )
    assert result.stdout.splitlines() == [
        "--no-daemon",
        "--no-daemon resume --last",
        "--no-daemon -- --no-daemon",
    ], result.stdout
