@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime" mkdir ".runtime"
if /i "%~1"=="on" type nul > ".runtime\eco-mode"
if /i "%~1"=="off" if exist ".runtime\eco-mode" del ".runtime\eco-mode"
if exist ".runtime\eco-mode" (echo Eco mode ON) else (echo Eco mode OFF)
