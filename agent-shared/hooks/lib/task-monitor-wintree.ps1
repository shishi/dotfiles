# Used by tm_activity in task-monitor-common.sh on Windows. Git Bash /proc does not list processes that
# a native Windows program starts, so walk the Windows process tree from the given process IDs and print
# one line: count|names|total CPU seconds. Windows reuses process IDs, so a process created before its
# recorded parent is not counted as a child. Keep this file ASCII: Windows PowerShell 5.1 reads a BOM-less
# file in the ANSI code page, and non-ASCII comments can break parsing while the exit code stays 0.
param([Parameter(ValueFromRemainingArguments = $true)][int[]]$Roots)

$all = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, KernelModeTime, UserModeTime, CreationDate
$byParent = @{}
$byId = @{}
foreach ($p in $all) {
    $byId[[int]$p.ProcessId] = $p
    $key = [int]$p.ParentProcessId
    if (-not $byParent.ContainsKey($key)) { $byParent[$key] = [System.Collections.Generic.List[object]]::new() }
    $byParent[$key].Add($p)
}
$seen = @{}
$queue = [System.Collections.Generic.Queue[int]]::new()
foreach ($r in $Roots) { if ($byId.ContainsKey($r)) { $queue.Enqueue($r) } }
while ($queue.Count -gt 0) {
    $id = $queue.Dequeue()
    if ($seen.ContainsKey($id)) { continue }
    $seen[$id] = $byId[$id]
    if ($byParent.ContainsKey($id)) {
        foreach ($child in $byParent[$id]) {
            if ($child.CreationDate -ge $byId[$id].CreationDate) { $queue.Enqueue([int]$child.ProcessId) }
        }
    }
}
$procs = @($seen.Values)
$cpu = ($procs | ForEach-Object { [double]$_.KernelModeTime + [double]$_.UserModeTime } | Measure-Object -Sum).Sum / 1e7
$names = ($procs | ForEach-Object { $_.Name -replace '\.exe$', '' } | Sort-Object -Unique) -join ','
'{0}|{1}|{2}' -f $procs.Count, $names, $cpu.ToString('0.00', [Globalization.CultureInfo]::InvariantCulture)
