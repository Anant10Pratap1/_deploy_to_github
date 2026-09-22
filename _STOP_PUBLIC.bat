@echo off
cd /d "%~dp0"

echo =====================================================
echo   Sanatan Drishti - take the site off the internet
echo =====================================================
echo.
echo  This stops the tunnel. The public address dies
echo  immediately and will not come back - the next
echo  _GO_PUBLIC.bat gets a different one.
echo.
echo  The site keeps running on this PC at
echo  http://localhost:8000
echo.

docker compose stop tunnel
docker compose rm -f tunnel

if exist "_PUBLIC_URL.txt" del "_PUBLIC_URL.txt"

echo.
echo  Done. The site is private again.
echo.
pause
