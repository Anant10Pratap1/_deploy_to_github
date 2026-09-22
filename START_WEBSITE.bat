@echo off
REM ====================================================================
REM  Sanatan Drishti - double-click this file to start the website.
REM
REM  The window STAYS OPEN if anything goes wrong, so you can read the
REM  error instead of it flashing shut.
REM ====================================================================

title Sanatan Drishti

cd /d "%~dp0"

echo.
echo ====================================================================
echo   SANATAN DRISHTI
echo ====================================================================
echo   Folder: %CD%
echo.

REM --- find a working Python -------------------------------------------
set PYEXE=

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 -c "import sys" >nul 2>&1
    if %ERRORLEVEL%==0 set PYEXE=py -3
)

if "%PYEXE%"=="" (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 set PYEXE=python
)

if "%PYEXE%"=="" (
    echo   PROBLEM: Windows cannot find Python.
    echo.
    echo   Python is either not installed, or not on your PATH.
    echo   Open a new terminal and try:    python --version
    echo   If that fails, reinstall Python and tick
    echo   "Add python.exe to PATH" during setup.
    echo.
    goto :done
)

echo   Using: %PYEXE%
%PYEXE% --version
echo.

REM --- is start.py actually here? --------------------------------------
if not exist "start.py" (
    echo   PROBLEM: start.py is not in this folder.
    echo.
    echo   This .bat file must sit in the same folder as start.py,
    echo   api.py and the web folder.
    echo.
    goto :done
)

REM --- go ---------------------------------------------------------------
%PYEXE% start.py %*

echo.
echo ====================================================================
echo   The server has stopped.
echo.
echo   If you see an error above, copy ALL of it and send it to Claude.
echo ====================================================================

:done
echo.
pause
