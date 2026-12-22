@echo off
rem Starts the latest CI test build without installing it (see CONTRIBUTING.md).
rem The execution policy is bypassed for this one process only; nothing is changed.
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0try-latest.ps1" %*
set "code=%errorlevel%"
rem Keep the window open on failure, so a double-click shows the message.
if not "%code%"=="0" pause
exit /b %code%
