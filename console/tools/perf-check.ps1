# Console perf sampler: per-cell Chrome process tree + console node server CPU / memory
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File tools\perf-check.ps1 -GapSec 10 -Label idle
param([int]$GapSec = 10, [string]$Label = 'idle', [int]$WarmupSec = 0)

$ErrorActionPreference = 'Stop'
$ports = @{ 'cell-1' = 9232; 'cell-2' = 9233 }

$allChrome = Get-CimInstance Win32_Process -Filter "Name='chrome.exe'"

function Get-Descendants([int]$rootPid, $procs) {
  $ids = New-Object System.Collections.Generic.List[int]
  $ids.Add($rootPid)
  $queue = New-Object System.Collections.Generic.Queue[int]
  $queue.Enqueue($rootPid)
  while ($queue.Count -gt 0) {
    $cur = $queue.Dequeue()
    foreach ($p in $procs) {
      if ($p.ParentProcessId -eq $cur -and -not $ids.Contains([int]$p.ProcessId)) {
        $ids.Add([int]$p.ProcessId)
        $queue.Enqueue([int]$p.ProcessId)
      }
    }
  }
  return $ids
}

$groups = @{}
foreach ($name in $ports.Keys) {
  $port = $ports[$name]
  $root = $allChrome | Where-Object { $_.CommandLine -and $_.CommandLine -match "--remote-debugging-port=$port(\s|$)" -and $_.CommandLine -notmatch '--type=' } | Select-Object -First 1
  if ($root) {
    $groups[$name] = @{ pids = (Get-Descendants ([int]$root.ProcessId) $allChrome); rootPid = [int]$root.ProcessId }
  } else {
    $groups[$name] = @{ pids = @(); rootPid = 0 }
  }
}
$srv = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine -match 'start\.mjs' } | Select-Object -First 1
$srvPid = 0
if ($srv) { $srvPid = [int]$srv.ProcessId }
$groups['server(node)'] = @{ pids = @($srvPid); rootPid = 0 }

function Snap {
  $s = @{}
  foreach ($g in $groups.Keys) {
    $cpu = 0.0; $ws = 0.0; $n = 0
    foreach ($id in $groups[$g].pids) {
      if ($id -le 0) { continue }
      $p = Get-Process -Id $id -ErrorAction SilentlyContinue
      if ($p) { $cpu += $p.TotalProcessorTime.TotalSeconds; $ws += $p.WorkingSet64 / 1MB; $n++ }
    }
    $s[$g] = @{ cpu = $cpu; ws = $ws; n = $n }
  }
  return $s
}

if ($WarmupSec -gt 0) { Start-Sleep -Seconds $WarmupSec }
$a = Snap
Start-Sleep -Seconds $GapSec
$b = Snap

Write-Output ("=== PERF [{0}] gap={1}s ===" -f $Label, $GapSec)
Write-Output ("{0,-14} {1,6} {2,10} {3,14} {4,14}" -f 'group', 'procs', 'memMB', 'cpuSec', 'singleCore%')
foreach ($g in ($groups.Keys | Sort-Object)) {
  $dcpu = $b[$g].cpu - $a[$g].cpu
  $pct = [math]::Round($dcpu / $GapSec * 100, 1)
  Write-Output ("{0,-14} {1,6} {2,10:N0} {3,14:N2} {4,14}" -f $g, $b[$g].n, $b[$g].ws, $dcpu, $pct)
}
$totalPct = 0.0; $totalWs = 0.0
foreach ($g in $groups.Keys) { $totalPct += ($b[$g].cpu - $a[$g].cpu) / $GapSec * 100; $totalWs += $b[$g].ws }
Write-Output ("TOTAL: mem {0:N0} MB, singleCore {1:N1}% (16 threads => whole machine {2:N1}%)" -f $totalWs, $totalPct, ($totalPct / 16))
