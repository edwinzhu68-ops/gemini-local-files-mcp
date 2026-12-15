@echo off
setlocal
cd /d "%~dp0"
call bridge.cmd share
if errorlevel 1 goto failed
call bridge.cmd copy
if errorlevel 1 goto failed
echo Paste the private URL into Gemini. Keep it secret.
pause
exit /b 0
:failed
echo Check bridge.cmd status. See README.md for setup and troubleshooting.
pause
exit /b 1
