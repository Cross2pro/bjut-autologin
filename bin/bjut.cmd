@echo off
setlocal
set "SELF=%~dp0"
if exist "%SELF%bjut.py" (
    set "ROOT=%SELF%"
) else if exist "%SELF%..\bjut.py" (
    for %%I in ("%SELF%..") do set "ROOT=%%~fI\"
) else (
    echo [ERROR] Cannot locate bjut.py >&2
    exit /b 1
)

set "PY=%ROOT%.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%ROOT%venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

set "HTTP_PROXY="
set "HTTPS_PROXY="
set "ALL_PROXY="
set "http_proxy="
set "https_proxy="
set "all_proxy="
set "SAND_HTTP_PROXY="
set "SAND_HTTPS_PROXY="
set "SAND_ALL_PROXY="
set "NO_PROXY=*"
set "no_proxy=*"
set "PYTHONWARNINGS=ignore"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

"%PY%" "%ROOT%bjut.py" %*
exit /b %ERRORLEVEL%
