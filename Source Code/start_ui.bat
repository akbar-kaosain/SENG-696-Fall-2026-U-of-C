@echo off
REM Opens the RefAgent web UI in your browser. Close this window to stop it.
cd /d "%~dp0"
python -m refagent ui
pause
