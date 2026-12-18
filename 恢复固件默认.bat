@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0dist\AsusFanCtl\AsusFanCtl.exe" (
  "%~dp0dist\AsusFanCtl\AsusFanCtl.exe" restore
  echo.
  pause
  exit /b 0
)
where python >nul 2>nul
if not errorlevel 1 (
  python "%~dp0fanctl.py" restore
  echo.
  pause
  exit /b 0
)
echo AsusFanCtl.exe was not found.
echo.
pause
exit /b 1
