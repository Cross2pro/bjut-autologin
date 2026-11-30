@echo off
setlocal
set "SELF=%~dp0"
if exist "%SELF%run.ps1" (
    set "ROOT=%SELF%"
) else if exist "%SELF%..\run.ps1" (
    for %%I in ("%SELF%..") do set "ROOT=%%~fI\"
) else (
    echo [ERROR] Cannot locate run.ps1 >&2
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%run.ps1" %*
exit /b %ERRORLEVEL%
