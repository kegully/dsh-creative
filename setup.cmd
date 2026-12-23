@echo off
setlocal EnableExtensions DisableDelayedExpansion

set "PACKAGE_DIR=%~dp0"
if "%PACKAGE_DIR:~-1%"=="\" set "PACKAGE_DIR=%PACKAGE_DIR:~0,-1%"
if not defined USERPROFILE (
  echo [ERROR] USERPROFILE is not defined. Cannot locate the AI-Creative user directory.
  exit /b 1
)

set "AI_HOME=%USERPROFILE%\AI-Creative"
set "VENV_DIR=%AI_HOME%\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "REQ_FILE=%PACKAGE_DIR%\requirements.txt"

echo [AI Creative] Preparing Python environment...
echo   Package: "%PACKAGE_DIR%"
echo   Environment: "%VENV_DIR%"

if not exist "%REQ_FILE%" (
  echo [ERROR] requirements.txt was not found:
  echo   "%REQ_FILE%"
  exit /b 1
)
if not exist "%AI_HOME%" (
  mkdir "%AI_HOME%"
  if errorlevel 1 (
    echo [ERROR] Could not create:
    echo   "%AI_HOME%"
    exit /b 1
  )
)

if exist "%VENV_DIR%" goto reuse_venv

echo [AI Creative] Creating virtual environment...
set "BASE_PY="
where py >nul 2>nul
if errorlevel 1 goto try_python
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto try_python
set "BASE_PY=py -3"
goto create_venv

:try_python
where python >nul 2>nul
if errorlevel 1 goto no_python
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto python_too_old
set "BASE_PY=python"
goto create_venv

:python_too_old
echo [ERROR] Python 3.10 or newer is required.
echo   The "py -3" and "python" commands were found but neither reported Python 3.10+.
echo   Install Python 3.10 or newer, then run setup.cmd again.
exit /b 1

:no_python
echo [ERROR] Python 3.10 or newer was not found.
echo   Install Python 3.10 or newer (with the py launcher or python on PATH),
echo   then run setup.cmd again.
exit /b 1

:create_venv
%BASE_PY% -m venv "%VENV_DIR%"
set "VENV_CODE=%ERRORLEVEL%"
if not "%VENV_CODE%"=="0" (
  echo [ERROR] Failed to create the virtual environment ^(exit code %VENV_CODE%^).
  echo   Target: "%VENV_DIR%"
  echo   Existing files, if any, were not deleted.
  echo   Fix the cause; if the new environment is incomplete, repair it or back up and remove it manually before rerunning.
  exit /b %VENV_CODE%
)
if not exist "%VENV_PY%" (
  echo [ERROR] Virtual environment creation did not produce:
  echo   "%VENV_PY%"
  echo   Existing files were not deleted. Fix the cause and run setup.cmd again.
  exit /b 1
)
goto check_env

:reuse_venv
echo [AI Creative] Reusing existing virtual environment.
if not exist "%VENV_PY%" (
  echo [ERROR] The existing virtual environment is incomplete:
  echo   "%VENV_DIR%"
  echo   Missing interpreter: "%VENV_PY%"
  echo   setup.cmd will not delete an existing environment. Repair it, or back up and remove it manually, then rerun.
  exit /b 1
)

:check_env
call :check_python "%VENV_PY%"
if errorlevel 1 exit /b 1

echo [AI Creative] Checking pip in the virtual environment...
"%VENV_PY%" -m pip --version >nul 2>nul
set "PIP_CHECK_CODE=%ERRORLEVEL%"
if not "%PIP_CHECK_CODE%"=="0" (
  echo [ERROR] pip is not available in the virtual environment ^(exit code %PIP_CHECK_CODE%^).
  echo   Virtual environment: "%VENV_DIR%"
  echo   The existing environment was kept. Repair it, or back it up and remove it manually, then rerun setup.cmd.
  exit /b %PIP_CHECK_CODE%
)

echo [AI Creative] Installing dependencies with the virtual environment interpreter...
"%VENV_PY%" -m pip install --disable-pip-version-check -r "%REQ_FILE%"
set "PIP_CODE=%ERRORLEVEL%"
if not "%PIP_CODE%"=="0" (
  echo [ERROR] Dependency installation failed ^(exit code %PIP_CODE%^).
  echo   The existing virtual environment was kept.
  echo   Check the network, proxy, package index, and Python version, then run setup.cmd again.
  exit /b %PIP_CODE%
)

echo [AI Creative] Verifying dependencies...
"%VENV_PY%" -c "import PIL, fontTools, mcp, anyio, pydantic" >nul 2>nul
set "IMPORT_CODE=%ERRORLEVEL%"
if not "%IMPORT_CODE%"=="0" (
  echo [ERROR] Dependency verification failed ^(exit code %IMPORT_CODE%^).
  echo   Required packages could not be imported: PIL, fontTools, mcp, anyio, pydantic
  echo   The existing virtual environment was kept. Detailed output follows:
  "%VENV_PY%" -c "import PIL, fontTools, mcp, anyio, pydantic"
  exit /b %IMPORT_CODE%
)

echo [AI Creative] Environment is ready:
echo   Python: "%VENV_PY%"
echo   Dependencies: Pillow, fonttools, mcp, anyio, pydantic
echo   Next: in DSH, disable and re-enable the dsh-creative plugin ^(or restart DSH^) so it rechecks the environment and registers the service.
echo   To start the web workbench: "%PACKAGE_DIR%\start_web.cmd"
exit /b 0

:check_python
set "CHECK_PY=%~1"
if not exist "%CHECK_PY%" (
  echo [ERROR] Python interpreter was not found:
  echo   "%CHECK_PY%"
  exit /b 1
)
"%CHECK_PY%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python 3.10 or newer is required at:
  echo   "%CHECK_PY%"
  "%CHECK_PY%" --version
  exit /b 1
)
echo [AI Creative] Python version:
"%CHECK_PY%" --version
exit /b 0
