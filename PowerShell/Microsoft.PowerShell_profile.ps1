$Env:Path += ";$HOME\scoop\persist\rustup\.cargo\bin"

# Tokyo Night
function prompt
{
    $path = $PWD.Path
    $branch = ''
    if ($PWD.Provider.Name -eq 'FileSystem') {
        $previousExitCode = $global:LASTEXITCODE
        try {
            $status = @(git --no-optional-locks status --porcelain -b 2>$null)
            if ($LASTEXITCODE -eq 0 -and $status.Count) {
                $branch = '  ' + ($status[0] -replace '^## ' -replace '\.\.\.[^ ]+')
                $branch += if ($status.Count -gt 1) { ' *' } else { ' ✓' }
            }
        } finally {
            $global:LASTEXITCODE = $previousExitCode
        }
    }

    $clock = [DateTime]::Now.ToString('yyyy-MM-dd HH:mm:ss')
    $column = [Math]::Max(1, $Host.UI.RawUI.WindowSize.Width - $clock.Length + 1)
    $wrap = if ($Host.UI.RawUI.LengthInBufferCells("$path$branch") -ge $column - 1) { "`n" }
    "`e[38;2;122;162;247m$path`e[38;2;187;154;247m$branch$wrap`e[${column}G`e[38;2;125;207;255m$clock`e[0m`n`e[38;2;158;206;106m❯`e[0m "
}

if (Get-Module PSReadLine) {
    Set-PSReadLineKeyHandler -Key ctrl+d -Function DeleteCharOrExit
    Set-PSReadLineKeyHandler -Key Tab -ScriptBlock {
        $ast = $tokens = $parseErrors = $null
        $cursor = 0
        [Microsoft.PowerShell.PSConsoleReadLine]::GetBufferState(
            [ref]$ast, [ref]$tokens, [ref]$parseErrors, [ref]$cursor)
        $command = $tokens | Where-Object {
            $_.Extent.EndOffset -eq $cursor -and
            $_.TokenFlags.HasFlag([System.Management.Automation.Language.TokenFlags]::CommandName) -and
            $_.Text -cin 'gP', 'gPF', 'gbD'
        }
        if ($command) {
            if ($cursor -eq $ast.Extent.EndOffset) {
                [Microsoft.PowerShell.PSConsoleReadLine]::Insert(' ')
            }
            return
        }
        [Microsoft.PowerShell.PSConsoleReadLine]::Complete()
    }

    Set-PSReadLineOption -Colors @{
        Command   = '#9ece6a'
        Parameter = '#a9b1d6'
        Operator  = '#bb9af7'
        Variable  = '#c0caf5'
        String    = '#e0af68'
        Number    = '#ff9e64'
        Type      = '#7dcfff'
        Comment   = '#565f89'
    }
}

if ($IsWindows -or $PSVersionTable.PSEdition -eq 'Desktop') {
    $launcher = Join-Path $HOME '.agent-shared/bin/git-bash.ps1'
    if (Test-Path -LiteralPath $launcher) {
        $env:CLAUDE_CODE_GIT_BASH_PATH = & $launcher -Resolve
    }
}

Set-Alias which Get-Command
Set-Alias sudo gsudo
Set-Alias g git

function ll { Get-ChildItem -Force @args }

Remove-Item Alias:gci, Alias:gl, Alias:gp, Alias:gm -Force -ErrorAction SilentlyContinue

function gs   { git status -sb @args }
function gco  { git checkout @args }
function gci  { git commit -m @args }
function gcia { git commit --amend @args }
function gl   { git log --graph --decorate --name-status @args }
function gg   { git grep @args }
function gd   { git diff @args }
function ga   { git add @args }
function gb   { git branch @args }
function gr   { git rebase @args }
function grc  { git rebase --continue @args }
function gra  { git rebase --abort @args }
function gm   { git merge @args }
function gmc  { git merge --continue @args }
function gma  { git merge --abort @args }
function gcl  { git clean --force @args }

function gp
{
    if ($MyInvocation.InvocationName -ceq 'gp') { git pull @args }
    elseif ($MyInvocation.InvocationName -ceq 'gP') { git push @args }
    else { throw 'Use gp (pull) or gP (push).' }
}

function gPf
{
    if ($MyInvocation.InvocationName -ceq 'gPf') { git push --force-with-lease @args }
    elseif ($MyInvocation.InvocationName -ceq 'gPF') { git push --force @args }
    else { throw 'Use gPf (--force-with-lease) or gPF (--force).' }
}

function gbf
{
    $branch = git branch --all |
        Where-Object { $_ -cnotmatch 'HEAD|\+' } |
        ForEach-Object { ($_ -replace '^\*', '').Trim() } |
        Where-Object { $_ } |
        fzf
    if ($branch) { git checkout $branch.Trim() }
}

function gbd
{
    if ($MyInvocation.InvocationName -ceq 'gbd') { $flag = '-d' }
    elseif ($MyInvocation.InvocationName -ceq 'gbD') { $flag = '-D' }
    else { throw 'Use gbd (-d) or gbD (-D).' }

    git branch --merged |
        Where-Object { $_ -cnotmatch '^[*+]|main|master' } |
        ForEach-Object { git branch $flag -- $_.Trim() }
}

# Keep Codex in-process so every launch inherits its caller's environment.
# Reusing the shared app-server daemon would drop pane-scoped variables.
function codex
{
    $codexExe = Get-Command codex -CommandType Application -ErrorAction Stop | Select-Object -First 1
    foreach ($arg in $args) {
        if ($arg -ceq '--') { break }
        if ($arg -ceq '--no-daemon') {
            & $codexExe.Source @args
            return
        }
    }
    & $codexExe.Source --no-daemon @args
}

# One scoop app per child process, so one failure does not abort the rest.
# See PowerShell/scoop-update-all.ps1 for why.
# Launched as an external 5.1 process rather than dot-called, so the exit code
# propagates the same way it does from nushell.
function scoop-update-all
{
    & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\scoop-update-all.ps1" @args
}
