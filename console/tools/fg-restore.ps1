# Restore foreground to PrevHwnd, but ONLY if current foreground is one of our cell Chrome windows. ASCII only.
param([long]$PrevHwnd = 0)
$tmp = Join-Path $PSScriptRoot '.tmp'
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$env:TMP = $tmp; $env:TEMP = $tmp
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class FGR {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
}
"@
if ($PrevHwnd -eq 0) { Write-Output 'no-prev'; exit 0 }
$fg = [FGR]::GetForegroundWindow()
if ($fg.ToInt64() -eq $PrevHwnd) { Write-Output 'already'; exit 0 }
$fgPid = [uint32]0
[void][FGR]::GetWindowThreadProcessId($fg, [ref]$fgPid)
$ci = Get-CimInstance Win32_Process -Filter "ProcessId=$fgPid" -ErrorAction SilentlyContinue
$isOurs = $false
if ($ci -and $ci.Name -eq 'chrome.exe' -and $ci.CommandLine -match 'ChromeProfiles') { $isOurs = $true }
if (-not $isOurs) { Write-Output 'not-ours'; exit 0 }
# ALT tap unlocks SetForegroundWindow for background processes
[FGR]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
[FGR]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
Start-Sleep -Milliseconds 60
$ok = [FGR]::SetForegroundWindow([IntPtr]$PrevHwnd)
if (-not $ok) {
  Start-Sleep -Milliseconds 120
  [FGR]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero)
  [FGR]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
  $ok = [FGR]::SetForegroundWindow([IntPtr]$PrevHwnd)
}
Write-Output ("restored=" + $ok)
