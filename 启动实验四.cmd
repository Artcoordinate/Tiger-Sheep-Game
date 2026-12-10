@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto ready
set "PY=%~dp0..\实验三环境\.venv\Scripts\python.exe"
if exist "%PY%" goto ready
echo Python environment not found. Install requirements-cnn.txt in .venv first.
pause
exit /b 1
:ready
set "TIGER_ENGINE=alphazero"
set "TIGER_ENGINE_API="
echo Open http://127.0.0.1:5000 and select AlphaZero (experiment 4 dual networks).
"%PY%" app.py
pause
