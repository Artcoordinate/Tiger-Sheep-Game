@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "TIGER_POLICY_MODEL="
set "TIGER_VALUE_MODEL="
set "exe=python"
if exist "..\实验三环境\.venv\Scripts\python.exe" set "exe=..\实验三环境\.venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "exe=.venv\Scripts\python.exe"
"%exe%" -X utf8 -u train_loop.py --forever
if errorlevel 1 (
    echo 运行失败，请检查上面的提示。新电脑请先运行 安装环境.cmd
    pause
    exit /b 1
)
pause
