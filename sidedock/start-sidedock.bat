@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

title SideDock 启动器

rem ---- 1. 找 Python（优先 py -3，其次 python） ----
set "PY="
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -c "import sys" >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 (
    python -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY=python"
  )
)
if not defined PY (
  echo.
  echo [SideDock] 没有找到 Python。
  echo 请先安装 Python 3.10 或更高版本：https://www.python.org/downloads/
  echo 安装时记得勾选 "Add python.exe to PATH"，装完再双击本文件。
  echo.
  pause
  exit /b 1
)

rem ---- 2. 检查 Pillow，缺了自动装（只装一次） ----
%PY% -c "import PIL" >nul 2>nul
if errorlevel 1 (
  echo.
  echo [SideDock] 首次运行，正在安装 Pillow 图像库（只需一次，几秒钟）...
  %PY% -m pip install pillow
  if errorlevel 1 (
    echo.
    echo [SideDock] Pillow 安装失败。请手动打开命令行运行：pip install pillow
    echo 装好后再双击本文件。
    echo.
    pause
    exit /b 1
  )
)

rem ---- 3. 启动（优先 pythonw：无黑窗；已在运行会唤回旧实例后自动退出） ----
if "%PY%"=="py -3" (
  start "" pyw -3 "%~dp0run_dock.py"
) else (
  where pythonw >nul 2>nul
  if not errorlevel 1 (
    start "" pythonw "%~dp0run_dock.py"
  ) else (
    start "" python "%~dp0run_dock.py"
  )
)
exit /b 0
