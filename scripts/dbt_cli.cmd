@echo off
if exist "%~dp0..\.venv\Scripts\python.exe" (
  "%~dp0..\.venv\Scripts\python.exe" -W ignore::RuntimeWarning:runpy -m dbt.cli.main %*
) else (
  python -W ignore::RuntimeWarning:runpy -m dbt.cli.main %*
)
