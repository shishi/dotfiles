# -Resolve だけを指定すると実行ファイルのパスを返す。
$ErrorActionPreference = 'Stop'

$git = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $git) {
    [Console]::Error.WriteLine('Git が見つかりません。Git for Windows を導入してから、もう一度実行してください。')
    exit 1
}
# PATH 上の bash.exe は WSL の場合がある。
$gitExecPath = & $git.Source --exec-path
if ($LASTEXITCODE -ne 0 -or -not $gitExecPath) {
    [Console]::Error.WriteLine('Git のインストール先を取得できませんでした。')
    exit 1
}
$bash = [IO.Path]::GetFullPath((Join-Path $gitExecPath '../../../bin/bash.exe'))
if (-not (Test-Path -LiteralPath $bash -PathType Leaf)) {
    [Console]::Error.WriteLine("Git Bash が見つかりません。$bash")
    exit 1
}
if ($args.Count -eq 1 -and $args[0] -ceq '-Resolve') {
    $bash
    return
}

$bashArguments = $args
if ($args.Count -gt 1 -and $args[0] -ceq '-Hook') {
    # PowerShell と Git Bash のホームは、環境変数 HOME によって異なる場合がある。
    $hookHome = $env:HOME
    if (-not $hookHome) {
        $hookHome = $HOME
    }
    $hookHome = $hookHome.Replace('\', '/')
    $bashArguments = @($args | Select-Object -Skip 1 | ForEach-Object {
        if ($_.StartsWith('~/')) {
            $hookHome + $_.Substring(1)
        } else {
            $_
        }
    })
}

# 従来の引数の処理では、空の引数や二重引用符を保つために Windows の引用規則で囲む。
if ($PSVersionTable.PSVersion -lt [Version]'7.3' -or $PSNativeCommandArgumentPassing -eq 'Legacy') {
    $bashArguments = @($bashArguments | ForEach-Object {
        '"' + ($_ -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
    })
}
if ($MyInvocation.ExpectingInput) {
    $input | & $bash @bashArguments
} else {
    & $bash @bashArguments
}
exit $LASTEXITCODE
