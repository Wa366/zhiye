@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
title 知页 · 安装依赖

if not exist ".venv\Scripts\python.exe" (
  echo [知页] 正在创建 Python 虚拟环境 .venv ……
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 -m venv ".venv"
  ) else (
    where python >nul 2>nul
    if errorlevel 1 (
      echo.
      echo [错误] 没有找到 Python。请先安装 Python 3.10 或更高版本，
      echo        安装时勾选“Add Python to PATH”，然后重新运行本脚本。
      echo.
      pause
      exit /b 1
    )
    python -m venv ".venv"
  )
  if not exist ".venv\Scripts\python.exe" (
    echo.
    echo [错误] 虚拟环境创建失败。请检查 Python 安装是否完整。
    echo.
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo.
  echo [错误] 需要 Python 3.10 或更高版本。请升级 Python 后删除 .venv 文件夹再重试。
  echo.
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m pip --version >nul 2>nul
if errorlevel 1 (
  echo [知页] 正在准备 pip ……
  ".venv\Scripts\python.exe" -m ensurepip --upgrade >nul 2>nul
)

set "UV=.venv\Scripts\uv.exe"
if exist "%UV%" (
  echo [知页] 使用 uv 安装依赖 ……
  "%UV%" pip install --python ".venv\Scripts\python.exe" -r "requirements.txt"
  if errorlevel 1 (
    echo [提示] uv 安装失败，改用 pip 重试 ……
    ".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
  )
) else (
  echo [知页] 使用 pip 安装依赖，首次可能需要几分钟 ……
  ".venv\Scripts\python.exe" -m pip install --upgrade pip
  if errorlevel 1 echo [提示] pip 升级失败，继续尝试安装运行依赖……
  ".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
)

if errorlevel 1 (
  echo.
  echo [错误] 依赖安装失败。请检查网络连接后重试。
  echo        如果下载很慢，可以改用镜像，例如：
  echo        .venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  echo        也可以使用其他可用的 PyPI 镜像。
  echo.
  pause
  exit /b 1
)

echo.
echo [知页] 依赖安装完成。现在可以双击「启动知页.bat」。
echo.
pause
endlocal
