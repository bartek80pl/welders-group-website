@echo off
rem Profil obrazu "xbox-gra" na LG OLED CX
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" tv.py preset xbox-gra %*
) else (
    py tv.py preset xbox-gra %*
)
if errorlevel 1 pause
