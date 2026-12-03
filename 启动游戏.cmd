@echo off
chcp 936 >nul
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" goto novenv
"%PY%" -c "import torch,numpy,flask" >nul 2>&1
if errorlevel 1 goto nodeps
set TIGER_ENGINE=cnn
echo Open http://127.0.0.1:5000 in your browser.
"%PY%" app.py
pause
exit /b

:novenv
echo [ERROR] .venv not found in this folder.
pause
exit /b

:nodeps
echo [ERROR] Missing packages. Run this first:
echo   .venv\Scripts\python.exe -m pip install -r requirements-cnn.txt
pause
exit /b
