@echo off
rem Profil obrazu "streaming-sdr" na LG OLED CX
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tv.py preset streaming-sdr %*
) else (
    py tv.py preset streaming-sdr %*
)
if errorlevel 1 pause
