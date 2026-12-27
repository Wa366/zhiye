@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
title 知页 · 本地智能复习

if not exist ".venv\Scripts\python.exe" (
  echo.
  echo [知页] 还没有找到运行环境 .venv。
  echo        请先双击运行「安装依赖.bat」，安装完成后再启动。
  echo.
  pause
  exit /b 1
)

echo.
echo [知页] 正在启动本地服务，数据只保存在这台电脑上。
echo [知页] 浏览器会自动打开，请稍候……
echo.
".venv\Scripts\python.exe" run.py %*
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
  echo.
  echo [知页] 启动失败（退出码 %CODE%）。请查看上面的提示。
  echo        常见原因：端口被占用、依赖未安装完整，或 Python 环境损坏。
  echo.
  pause
)
exit /b %CODE%
