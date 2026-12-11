@echo off
setlocal
set "DETTATO_WEIGHTS=%~dp0weights"
set "DETTATO_OUTPUT=%~dp0dettato_out"
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
set "DETTATO_PYTHON=%~dp0.venv\Scripts\python.exe"

"%DETTATO_PYTHON%" -m dettato -o "%DETTATO_OUTPUT%" %*
exit /b %ERRORLEVEL%
