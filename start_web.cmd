@echo off
setlocal EnableExtensions

set "PACKAGE_DIR=%~dp0"
if "%PACKAGE_DIR:~-1%"=="\" set "PACKAGE_DIR=%PACKAGE_DIR:~0,-1%"
if not defined USERPROFILE (
  echo [AI Creative] USERPROFILE is not defined. Cannot locate the AI-Creative user directory.
  exit /b 1
)
set "PYTHON_EXE=%USERPROFILE%\AI-Creative\.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
  echo [AI Creative] Python virtual environment was not found:
  echo   %PYTHON_EXE%
  echo Create it and install requirements.txt as described in README.md.
  exit /b 1
)

if not exist "%PACKAGE_DIR%\scripts\server.py" (
  echo [AI Creative] Missing scripts\server.py in:
  echo   %PACKAGE_DIR%
  exit /b 1
)

if not defined AI_CREATIVE_DATA_DIR set "AI_CREATIVE_DATA_DIR=%USERPROFILE%\AI-Creative\data"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "PORT=8000"
if not "%~1"=="" set "PORT=%~1"

echo [AI Creative] Starting the local-only web workbench:
echo   http://127.0.0.1:%PORT%/
echo   Data directory: %AI_CREATIVE_DATA_DIR%
echo Press Ctrl+C to stop.
echo.

"%PYTHON_EXE%" "%PACKAGE_DIR%\scripts\server.py" --host 127.0.0.1 --port "%PORT%"
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" echo [AI Creative] Server exited with code %EXIT_CODE%.
exit /b %EXIT_CODE%
