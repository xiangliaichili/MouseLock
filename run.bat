@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo.
    echo 尚未安装运行环境。
    echo 请先双击 setup.bat 完成安装。
    echo.
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
exit /b 0
