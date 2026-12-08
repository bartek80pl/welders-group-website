@echo off
rem Profil obrazu "dzien" na LG OLED CX
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tv.py preset dzien %*
) else (
    py tv.py preset dzien %*
)
if errorlevel 1 pause
