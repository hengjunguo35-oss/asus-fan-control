@echo off
setlocal
if exist "%~dp0dist\AsusFanCtl\AsusFanCtl.exe" (
  "%~dp0dist\AsusFanCtl\AsusFanCtl.exe" %*
) else (
  python "%~dp0fanctl.py" %*
)
