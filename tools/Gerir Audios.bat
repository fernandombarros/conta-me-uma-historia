@echo off
cd /d "%~dp0"

where pyw >nul 2>&1
if %errorlevel%==0 (
    start "" pyw "%~dp0gerir_audios.py"
    exit /b
)

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0gerir_audios.py"
    exit /b
)

where py >nul 2>&1
if %errorlevel%==0 (
    py "%~dp0gerir_audios.py"
    if errorlevel 1 pause
    exit /b
)

python "%~dp0gerir_audios.py"
if errorlevel 1 pause