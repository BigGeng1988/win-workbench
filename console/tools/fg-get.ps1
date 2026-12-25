# Print current foreground window handle (decimal). ASCII only.
$tmp = Join-Path $PSScriptRoot '.tmp'
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$env:TMP = $tmp; $env:TEMP = $tmp
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class FG {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}
"@
Write-Output ([FG]::GetForegroundWindow().ToInt64())
