@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run the one-time setup in README.md first.
  pause
  exit /b 1
)
echo Open http://127.0.0.1:8111 after startup.
".venv\Scripts\python.exe" gateway.py serve
pause
