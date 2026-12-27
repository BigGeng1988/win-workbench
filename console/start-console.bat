@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

title Chrome 多格中控台

rem ---- 1. 检查 Node.js ----
where node >nul 2>nul
if errorlevel 1 (
  echo.
  echo [中控台] 没有找到 Node.js。
  echo 请先安装 Node.js 22 或更高版本：https://nodejs.org/
  echo 装完再双击本文件。
  echo.
  pause
  exit /b 1
)

rem ---- 2. 首次运行自动生成 config.json ----
if not exist "config.json" (
  echo [中控台] 首次运行，正在生成 config.json ...
  node init-config.mjs
  if errorlevel 1 (
    echo [中控台] 生成配置失败，请检查 Node.js 版本（需要 22+）。
    pause
    exit /b 1
  )
)

rem ---- 3. 拉起格子 Chrome + 启动本地服务（Ctrl+C 只停服务，格子继续后台跑） ----
echo.
echo [中控台] 启动中... 就绪后浏览器打开 http://127.0.0.1:8788/
echo [中控台] 关闭格子：另开命令行运行  node start.mjs down
echo.
node start.mjs up
if errorlevel 1 (
  echo.
  echo [中控台] 启动失败，请把上面的报错信息发给作者。
  pause
)
