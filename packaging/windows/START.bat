@echo off
setlocal
set "DETTATO_WEIGHTS=%~dp0weights"
set "DETTATO_OUTPUT=%~dp0dettato_out"
set "HF_HUB_OFFLINE=1"
set "PATH=%~dp0ffmpeg;%PATH%"
set "QT_PLUGIN_PATH="
set "QT_QPA_PLATFORM_PLUGIN_PATH="
if not exist "%~dp0runtime\pythonw.exe" (
    echo Extract the whole ZIP before running START.bat.
    pause
    exit /b 1
)
start "" "%~dp0runtime\pythonw.exe" -B "%~dp0runtime\launch.py" %*
exit /b %ERRORLEVEL%
