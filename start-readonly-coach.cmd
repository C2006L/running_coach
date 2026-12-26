@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" -B scripts\readonly_coach.py %*
pause
