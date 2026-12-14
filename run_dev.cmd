@echo off
setlocal
chcp 65001 >nul
set "ENTRY=%~dp0tools\game_catalog\launch.py"
where py >nul 2>nul
if not errorlevel 1 (
  py -3.11 -B -X utf8 "%ENTRY%" %*
) else (
  python -B -X utf8 "%ENTRY%" %*
)
set "RC=%errorlevel%"
if "%~1"=="" pause
exit /b %RC%
