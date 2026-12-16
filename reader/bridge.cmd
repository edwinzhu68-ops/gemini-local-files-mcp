@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="configure" (
  python -X utf8 configure.py
  exit /b
)
if /i "%~1"=="setup" (
  if not exist ".venv\Scripts\python.exe" python -m venv .venv
  ".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt
  exit /b
)
if not exist ".venv\Scripts\python.exe" (
  echo Run bridge.cmd setup first.
  exit /b 1
)
if /i "%~1"=="approve" (
  ".venv\Scripts\python.exe" -X utf8 launch.py approve "%~2"
  exit /b
)
".venv\Scripts\python.exe" -X utf8 launch.py "%~1"
