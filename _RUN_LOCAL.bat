@echo off
setlocal
cd /d "%~dp0"

echo ======================================================
echo   SANATAN DRISHTI - running the agent on this laptop
echo ======================================================
echo.
echo  This runs the real agent locally, with no Docker and
echo  nothing published to the internet. Only this computer
echo  can reach it.
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo  ERROR: Python is not on your PATH.
  echo.
  echo  Install it from https://python.org/downloads and tick
  echo  "Add python.exe to PATH" on the first screen, then run
  echo  this file again.
  echo.
  pause
  exit /b 1
)

if not exist ".env" (
  if exist ".env.example" (
    echo  No .env file found - creating one from .env.example.
    copy /y ".env.example" ".env" >nul
    echo.
    echo  Open .env in Notepad and put your GEMINI_API_KEY in it,
    echo  then run this file again. You can also skip that and add
    echo  a provider in the control panel once the site is up.
    echo.
  )
)

echo  [1/2] Checking packages (first run takes a few minutes)...
python -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo.
  echo  ERROR: the packages could not be installed. The lines above
  echo  say why. Most often it is a network problem - try again.
  echo.
  pause
  exit /b 1
)

echo  [2/2] Starting the server...
echo.

REM Give the server a moment, then open the demo in the browser.
start "" /b cmd /c "timeout /t 6 /nobreak >nul & start http://localhost:8000/demo"

python start.py --port 8000

echo.
echo  The server has stopped.
pause
