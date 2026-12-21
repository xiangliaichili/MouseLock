@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   鼠标锁 - 安装运行环境
echo ============================================
echo.

if exist ".venv\Scripts\python.exe" goto install

where py >nul 2>nul
if errorlevel 1 goto use_python

echo [1/3] 正在创建虚拟环境（优先 Python 3.14）...
py -3.14 -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto created
py -3 -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto created
goto create_failed

:use_python
echo [1/3] 正在使用 python 创建虚拟环境...
python -m venv .venv
if not exist ".venv\Scripts\python.exe" goto create_failed

:created
echo       虚拟环境创建完成。
goto install

:create_failed
echo.
echo [错误] 未能创建虚拟环境。
echo        请先安装 Python 3.10 - 3.14，安装时勾选 "Add Python to PATH"。
echo        下载地址：https://www.python.org/downloads/
echo.
pause
exit /b 1

:install
echo [2/3] 检查 Python 版本...
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo.
    echo [错误] Python 版本过低，需要 3.10 或更高版本。
    echo        请删除 .venv 文件夹后，安装新版 Python 再运行本脚本。
    echo.
    pause
    exit /b 1
)

echo [3/3] 安装依赖（首次需要联网，约 1-3 分钟）...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --timeout 30 --retries 2 -r requirements.txt
if not errorlevel 1 goto install_ok
echo.
echo 官方源安装失败，正在尝试国内镜像...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check --timeout 30 -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 goto install_failed
:install_ok

echo.
echo ============================================
echo   安装完成！
echo   请双击 run.bat 启动鼠标锁。
echo ============================================
echo.
pause
exit /b 0

:install_failed
echo.
echo [错误] 依赖安装失败，请检查网络后重试。
echo        如果公司/学校网络有限制，可尝试设置国内镜像：
echo        .venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
echo.
pause
exit /b 1
