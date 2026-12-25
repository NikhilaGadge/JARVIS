@echo off
rem Starts Jarvis. The Python environment is kept on the local disk because
rem Google Drive makes it slow to load. Set the same UV_PROJECT_ENVIRONMENT
rem before running other uv commands here, such as uv add.
setlocal
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.venvs\jarvis"
set "VIRTUAL_ENV="
uv run --quiet --project "%~dp0." python "%~dp0jarvis.py" %*
