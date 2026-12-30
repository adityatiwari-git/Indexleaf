@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  where py >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv
  ) else (
    py -3 -m venv .venv
  )
)
if not exist "%PY%" goto failed
"%PY%" -m pip install --disable-pip-version-check --quiet --requirement requirements.txt
if errorlevel 1 goto failed
"%PY%" run.py
if errorlevel 1 goto failed
exit /b 0
:failed
echo Indexleaf could not start. Check Python 3.10 or newer and the messages above.
pause
exit /b 1
