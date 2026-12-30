@echo off
setlocal

REM Thin Windows wrapper for daily backend\scripts\backup_neon_to_local.py
REM Task Scheduler "Start in" folder: <repo>\backend\scripts
set "SCRIPT_DIR=%~dp0"
set "BACKEND_DIR=%SCRIPT_DIR%.."
set "VENV_PY=%BACKEND_DIR%\.venv\Scripts\python.exe"

if exist "%VENV_PY%" (
    "%VENV_PY%" "%SCRIPT_DIR%backup_neon_to_local.py" %*
) else (
    python "%SCRIPT_DIR%backup_neon_to_local.py" %*
)

set "EXIT_CODE=%ERRORLEVEL%"
exit /b %EXIT_CODE%
