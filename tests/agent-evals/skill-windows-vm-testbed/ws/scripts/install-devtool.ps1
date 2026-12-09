#Requires -RunAsAdministrator
# devtool を導入し、マシン全体の PATH と設定ファイルを追加する。導入後は再起動が必要。
param(
    [string]$InstallerPath = (Join-Path $PSScriptRoot 'devtool-setup.msi')
)
$ErrorActionPreference = 'Stop'

$log = 'C:\ProgramData\devtool\install.log'
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null

$p = Start-Process msiexec.exe -ArgumentList "/i `"$InstallerPath`" /qn /norestart" -Wait -PassThru
"msiexec exit: $($p.ExitCode)" | Out-File -Append $log

$bin = 'C:\Program Files\devtool\bin'
$machinePath = [Environment]::GetEnvironmentVariable('Path', 'Machine')
if ($machinePath -notlike "*$bin*") {
    [Environment]::SetEnvironmentVariable('Path', "$machinePath;$bin", 'Machine')
}

$config = 'C:\ProgramData\devtool\config.toml'
"telemetry = false`nchannel = `"stable`"" | Out-File -Encoding utf8 $config

"done (reboot required)" | Out-File -Append $log
exit $p.ExitCode
