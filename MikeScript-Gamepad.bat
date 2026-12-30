@echo off
REM Double-click to open MikeScript Gamepad.
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo First run: setting things up.
  call "%~dp0Install.bat"
)
if not exist "%~dp0.venv\Scripts\pythonw.exe" exit /b 1
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0app\gui.py" %*
