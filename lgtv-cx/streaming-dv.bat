@echo off
rem Profil obrazu "streaming-dv" na LG OLED CX
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tv.py preset streaming-dv %*
) else (
    py tv.py preset streaming-dv %*
)
if errorlevel 1 pause
