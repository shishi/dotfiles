# PowerShell から setup.sh を実行する入口。どの入口でも結果が同じになるよう、設定の処理はすべて setup.sh に書く。
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'agent-shared/bin/git-bash.ps1') "$($PSScriptRoot -replace '\\', '/')/setup.sh" @args
exit $LASTEXITCODE
