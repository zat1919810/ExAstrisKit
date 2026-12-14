@echo off
setlocal
chcp 65001 >nul
"%~dp0runtime\python.exe" -I -S -B -X utf8 "%~dp0tools\game_catalog\launch.py" %*
set "RC=%errorlevel%"
if "%~1"=="" pause
exit /b %RC%
