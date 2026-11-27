@echo off
cd /d "%~dp0"
"C://Users//189//AppData//Local//Programs//Python//Python313//python.exe" -m venv .venv
set PYTHONPATH=
".venv\Scripts\python.exe" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
".venv\Scripts\python.exe" -m pip install PySide6-Essentials==6.12.0 shiboken6==6.12.0 pillow -i https://pypi.tuna.tsinghua.edu.cn/simple
echo Done.
pause
