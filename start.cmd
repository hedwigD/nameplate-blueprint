@echo off
setlocal
set "PATH=%LOCALAPPDATA%\Programs\OpenAI\Codex\bin;%~dp0.codex-cli\bin;%PATH%"
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
    echo Please run install.ps1 first. See docs\INSTALL.md.
    exit /b 1
)
pushd "%~dp0" || exit /b 1
start "" "%~dp0.venv\Scripts\pythonw.exe" -m nameplate_app %*
set "NAMEPLATE_EXIT=%ERRORLEVEL%"
popd
exit /b %NAMEPLATE_EXIT%
