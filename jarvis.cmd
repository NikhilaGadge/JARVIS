@echo off
rem Opens the Jarvis window. "jarvis --text" chats in the terminal instead, and
rem "jarvis --shortcut" puts an icon on the desktop. "jarvis --hud --demo" opens
rem the window with invented data.
rem The Python environment is kept on the local disk because Google Drive makes
rem it slow to load. Set the same UV_PROJECT_ENVIRONMENT before running other uv
rem commands here, such as uv add.
setlocal
set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.venvs\jarvis"
set "VIRTUAL_ENV="
if "%~1"=="" goto window
if "%~1"=="--hud" goto window
if "%~1"=="--demo" goto window
uv run --quiet --project "%~dp0." python "%~dp0jarvis.py" %*
exit /b

:window
uv sync --quiet --inexact --project "%~dp0." || exit /b
rem uvw hides the console. Python's own pythonw shows one in some versions.
start "" uvw run --quiet --no-sync --project "%~dp0." python "%~dp0jarvis.py" %*
