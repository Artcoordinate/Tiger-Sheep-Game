@echo off
chcp 936 >nul
cd /d "%~dp0"
set "PY=%~dp0..\实验三环境\.venv\Scripts\python.exe"
if exist "%PY%" goto ready
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto check
python -m venv .venv
if errorlevel 1 goto failed
:check
"%PY%" -c "import torch,numpy,flask" >nul 2>&1
if not errorlevel 1 goto ready
"%PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto failed
"%PY%" -m pip install -r requirements-cnn.txt
if errorlevel 1 goto failed
:ready
set TIGER_ENGINE=cnn
set TIGER_ENGINE_API=
"%PY%" run_game.py
pause
exit /b
:failed
echo Setup failed. See README.md for manual setup.
pause
