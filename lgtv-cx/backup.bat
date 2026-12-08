@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tv.py backup %*
) else (
    py tv.py backup %*
)
pause
