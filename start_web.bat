@echo off
chcp 65001 >nul
setlocal
"D:\Program Files\Python311\python.exe" "D:\Dev\Projects\Personal\project-hub\service_cli.py" guandan start %*
set "HUB_EXIT=%ERRORLEVEL%"
if not "%HUB_EXIT%"=="0" pause
exit /b %HUB_EXIT%
