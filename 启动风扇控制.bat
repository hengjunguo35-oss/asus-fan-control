@echo off
setlocal
cd /d "%~dp0"
set "APP=%~dp0dist\AsusFanControl\AsusFanControl.exe"
if exist "%APP%" (
  start "" "%APP%"
  exit /b 0
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw "%~dp0fan_gui.py"
  exit /b 0
)
where python >nul 2>nul
if not errorlevel 1 (
  start "" python "%~dp0fan_gui.py"
  exit /b 0
)
echo AsusFanControl.exe and Python were not found.
echo Please keep the dist\AsusFanControl folder (including _internal) intact.
pause
exit /b 1
