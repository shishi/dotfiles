# PowerShell から setup.sh を実行する入口。どの入口でも結果が同じになるよう、設定の処理はすべて setup.sh に書く。
# 先頭の BOM は、Windows PowerShell 5.1 に日本語を正しく読ませるために要る。

$git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $git) {
    [Console]::Error.WriteLine('Git が見つかりません。Git for Windows を導入してから、もう一度実行してください。')
    exit 1
}
# PATH から探すと、System32 の bash.exe (WSL) に当たることがある。
$bash = [IO.Path]::GetFullPath((Join-Path (& $git.Source --exec-path) '../../../bin/bash.exe'))
if (-not (Test-Path -LiteralPath $bash)) {
    [Console]::Error.WriteLine("Git Bash が見つかりません: $bash")
    exit 1
}
& $bash "$($PSScriptRoot -replace '\\', '/')/setup.sh" @args
exit $LASTEXITCODE
