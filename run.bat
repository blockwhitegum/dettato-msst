@echo off
setlocal
set "DETTATO_WEIGHTS=%~dp0weights"
set "DETTATO_OUTPUT=%~dp0dettato_out"
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
start "" "%~dp0.venv\Scripts\pythonw.exe" -m dettato.gui %*
exit /b %ERRORLEVEL%
