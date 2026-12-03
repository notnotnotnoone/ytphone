@echo off
rem Run ytphone from this folder without installing it.
rem Opens in Windows Terminal if available (renders the TUI properly), else this window.
cd /d "%~dp0"
where uv >nul 2>nul || (echo uv is required: https://docs.astral.sh/uv/ & pause & exit /b 1)
where wt >nul 2>nul
if %errorlevel%==0 if not defined WT_SESSION (
    start "" wt -d "%~dp0" cmd /k "uv run --project . python ytphone.py %*"
    exit /b
)
uv run --project . python ytphone.py %*
if errorlevel 1 pause
