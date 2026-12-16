@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements-cnn.txt
if errorlevel 1 goto failed
echo 安装成功。请启动训练控制台。
pause
exit /b 0
:failed
echo 安装失败，请检查 Python 版本、网络和磁盘空间。
pause
exit /b 1
