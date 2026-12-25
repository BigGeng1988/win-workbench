# 窗口占位检测：输出当前前台窗口 + 所有可见 Chrome 顶层窗口的位置（用于验证"不抢焦点/屏外运行"）
# 所有临时编译文件重定向到脚本目录，避免写系统盘 Temp
$tmp = Join-Path $PSScriptRoot '.tmp'
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$env:TMP = $tmp; $env:TEMP = $tmp

Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class W32 {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT r);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr hWnd, StringBuilder sb, int n);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  public struct RECT { public int L, T, R, B; }
}
"@

function Get-Text([IntPtr]$h) {
  $sb = New-Object System.Text.StringBuilder 256
  [void][W32]::GetWindowText($h, $sb, 256)
  return $sb.ToString()
}

$fg = [W32]::GetForegroundWindow()
$fgPid = 0; [void][W32]::GetWindowThreadProcessId($fg, [ref]$fgPid)
$fgProc = Get-Process -Id $fgPid -ErrorAction SilentlyContinue
Write-Output ("FOREGROUND pid={0} proc={1} title={2}" -f $fgPid, $fgProc.ProcessName, (Get-Text $fg))

Write-Output '--- CHROME WINDOWS ---'
Get-Process chrome -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object {
  $r = New-Object W32+RECT
  [void][W32]::GetWindowRect($_.MainWindowHandle, [ref]$r)
  Write-Output ("pid={0} hwnd={1} visible={2} iconic={3} rect=({4},{5})-({6},{7}) title={8}" -f $_.Id, $_.MainWindowHandle, [W32]::IsWindowVisible($_.MainWindowHandle), [W32]::IsIconic($_.MainWindowHandle), $r.L, $r.T, $r.R, $r.B, $_.MainWindowTitle)
}
