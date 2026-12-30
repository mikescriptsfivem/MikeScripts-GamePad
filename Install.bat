@echo off
setlocal
title MikeScript Gamepad - Setup
echo.
echo  MikeScript Gamepad - one-time setup
echo  Installs Python (if needed), the ViGEmBus driver and two packages.
echo  Click Yes on any Windows prompts.
echo.

REM --- 1) Python 3.11 or newer
call :find_python
if not defined PY (
  echo Installing Python 3.12 ...
  winget install --id Python.Python.3.12 -e --scope user --accept-source-agreements --accept-package-agreements
  call :find_python
)
if not defined PY (
  echo.
  echo  Python 3.11 or newer was not found. Install it from https://python.org
  echo  and run Install.bat again.
  pause
  exit /b 1
)

REM --- 2) Driver (the virtual Xbox controller)
sc query ViGEmBus >nul 2>nul
if errorlevel 1 (
  echo Installing the ViGEmBus driver ...
  winget install --id ViGEm.ViGEmBus -e --accept-source-agreements --accept-package-agreements
)

REM --- 3) Packages, in a private folder so nothing else on the PC is touched
echo Installing packages ...
%PY% -m venv "%~dp0.venv"
if errorlevel 1 goto :failed
REM vgamepad carries an older driver installer; we installed the final one above
set "VGAMEPAD_SKIP_VIGEMBUS_INSTALL=true"
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0app\requirements.txt"
if errorlevel 1 goto :failed

echo.
sc query ViGEmBus >nul 2>nul
if errorlevel 1 (
  echo  Almost done, but the ViGEmBus driver is not running yet.
  echo  Reboot. If it still is not found, install it from:
  echo  https://github.com/nefarius/ViGEmBus/releases
) else (
  echo  All set. Double-click MikeScript-Gamepad.bat to start.
)
pause
exit /b 0

:failed
echo.
echo  Something went wrong above. Check your internet connection and try again.
pause
exit /b 1

:find_python
set "PY="
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
call :try py -3.12
call :try py -3
call :try python
goto :eof

:try
if defined PY goto :eof
%* -c "import sys,tkinter;sys.exit(sys.version_info<(3,11))" >nul 2>nul
if not errorlevel 1 set PY=%*
goto :eof
