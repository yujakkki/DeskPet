@echo off
REM 首次运行：创建虚拟环境并安装依赖。需要 Python 3.10+ 且已加入 PATH。
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo DeskPet: 找不到 python。请先安装 Python 3.10+，安装时勾选 "Add Python to PATH"。
  pause
  exit /b 1
)

python -m venv .venv
if errorlevel 1 (
  echo DeskPet: 创建虚拟环境失败。
  pause
  exit /b 1
)

set PYTHONPATH=
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt

echo.
echo Done. 双击 start.bat 启动。
pause
