@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "NAMEPLATE_INSTALL_EXIT=%ERRORLEVEL%"
echo(
if "%NAMEPLATE_INSTALL_EXIT%"=="0" (
    echo Installation complete. Open start.cmd to launch the app.
) else (
    echo Installation failed. See docs\INSTALL.md.
)
pause
exit /b %NAMEPLATE_INSTALL_EXIT%
