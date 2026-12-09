param([switch]$DryRun)
$ErrorActionPreference = 'Stop'

$src = 'C:\Users\me'
$dest = 'nas:pc-backup/current'
$log = "$PSScriptRoot\logs\backup-$(Get-Date -Format yyyyMMdd).log"

if ($DryRun) {
    # VSS を使わずに元の場所から試す
    $root = $src
} else {
    $shadow = (Get-WmiObject -List Win32_ShadowCopy).Create('C:\', 'ClientAccessible')
    $sc = Get-WmiObject Win32_ShadowCopy | Where-Object { $_.ID -eq $shadow.ShadowID }
    $link = 'C:\vss-backup'
    cmd /c mklink /d $link "$($sc.DeviceObject)\" | Out-Null
    $root = "$link\Users\me"
}

$args = @('sync', $root, $dest, '--filter-from', "$PSScriptRoot\filters.txt",
          '--log-file', $log, '--log-level', 'INFO', '--transfers', '4')
if ($DryRun) { $args += '--dry-run' }

rclone @args
$rc = $LASTEXITCODE

if (-not $DryRun) {
    cmd /c rmdir $link
    $sc.Delete()
}
exit $rc
