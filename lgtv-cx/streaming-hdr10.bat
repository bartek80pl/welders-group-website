@echo off
rem Profil obrazu "streaming-hdr10" na LG OLED CX
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tv.py preset streaming-hdr10 %*
) else (
    py tv.py preset streaming-hdr10 %*
)
if errorlevel 1 pause
