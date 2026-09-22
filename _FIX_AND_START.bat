@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
set LOG=_restart_log.txt

echo ============================================
echo  Sanatan Drishti - restart and diagnose
echo ============================================
echo.

echo Sanatan Drishti restart log > "%LOG%"
echo Folder: %CD% >> "%LOG%"
echo. >> "%LOG%"

echo [1/6] Checking Docker engine...
echo ---- DOCKER VERSION ---- >> "%LOG%"
docker version >> "%LOG%" 2>&1
if errorlevel 1 (
  echo.
  echo  ERROR: Docker is not responding. Open Docker Desktop, wait
  echo  until it says "Engine running", then run this file again.
  echo.
  echo DOCKER NOT RESPONDING >> "%LOG%"
  pause
  exit /b 1
)

echo [2/6] Current container state...
echo ---- COMPOSE PS BEFORE ---- >> "%LOG%"
docker compose ps -a >> "%LOG%" 2>&1

echo [3/6] Stopping the old container...
echo ---- COMPOSE DOWN ---- >> "%LOG%"
docker compose down >> "%LOG%" 2>&1

echo [4/6] Rebuilding and starting (takes a minute)...
echo ---- COMPOSE UP ---- >> "%LOG%"
docker compose up -d --build --force-recreate >> "%LOG%" 2>&1

echo [5/6] Waiting 20 seconds for the server to boot...
timeout /t 20 /nobreak >nul

echo [6/6] Collecting status, logs and health...
echo ---- COMPOSE PS AFTER ---- >> "%LOG%"
docker compose ps >> "%LOG%" 2>&1
echo ---- CONTAINER LOGS ---- >> "%LOG%"
docker compose logs --tail 100 >> "%LOG%" 2>&1
echo ---- HEALTH CHECK ---- >> "%LOG%"
curl -s -m 15 http://localhost:8000/api/health >> "%LOG%" 2>&1
echo. >> "%LOG%"

type "%LOG%"

echo.
echo ============================================
echo  Now open:  http://localhost:8000/admin.html
echo.
echo  The admin token is the ADMIN_TOKEN line in
echo  your .env file. It is deliberately not
echo  printed here: this file is safe to publish,
echo  and .env never is.
echo ============================================
echo.
pause
