@echo off
call "%~dp0stop_web.bat" %*
exit /b %ERRORLEVEL%
