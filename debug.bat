@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo 尚未安装运行环境，请先双击 setup.bat。
    pause
    exit /b 1
)

echo 正在以调试模式启动（关闭窗口即退出程序）...
".venv\Scripts\python.exe" "%~dp0app.py"
echo.
echo 程序已退出，退出码：%errorlevel%
pause
