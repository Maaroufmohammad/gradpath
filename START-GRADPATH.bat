@echo off
title GradPath
cd /d "%~dp0"
set "PY=python"
if exist "%USERPROFILE%\anaconda3\python.exe" set "PY=%USERPROFILE%\anaconda3\python.exe"
if exist ".venv\ready-2.txt" goto run
echo Setting up GradPath. This only happens the first time and after some updates...
if not exist ".venv\Scripts\python.exe" "%PY%" -m venv .venv || goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt > setup-log.txt 2>&1 || goto failed
echo ok> ".venv\ready-2.txt"
:run
echo.
echo GradPath is starting. Keep this window open while you use it.
echo Address: http://127.0.0.1:5000
start "" /b cmd /c "timeout /t 4 /nobreak >nul & start http://127.0.0.1:5000"
".venv\Scripts\python.exe" app.py
pause
exit /b
:failed
echo Setup did not work. Look at setup-log.txt in this folder.
pause
