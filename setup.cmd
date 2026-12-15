@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -X utf8 -m unittest -q
if errorlevel 1 exit /b 1
".venv\Scripts\python.exe" -X utf8 native.py install
if errorlevel 1 exit /b 1
echo Run login.cmd for background Chrome, or switch-account.cmd and choose /chrome for extension mode.
echo In your preferred CLI, use one of the following:
echo codex mcp add gemini_chat -- "%CD%\.venv\Scripts\python.exe" -X utf8 "%CD%\bridge.py" Codex
echo claude mcp add --scope user --transport stdio gemini_chat -- "%CD%\.venv\Scripts\python.exe" -X utf8 "%CD%\bridge.py" Claude
