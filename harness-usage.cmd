@echo off
setlocal
where uv >nul 2>nul
if errorlevel 1 (
  echo harness-usage requires uv: https://docs.astral.sh/uv/
  exit /b 1
)
uv run --project "%~dp0." --quiet harness-usage %*
exit /b %errorlevel%
