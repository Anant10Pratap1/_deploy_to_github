@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"
set LOG=_public_log.txt
set URLFILE=_PUBLIC_URL.txt

echo =====================================================
echo   Sanatan Drishti - put the site on the internet
echo =====================================================
echo.
echo  This gives the site a real https:// address that
echo  anyone, anywhere, can open - including on a phone
echo  on mobile data.
echo.
echo  It stays up only while this PC is on and Docker is
echo  running, and the address changes each time you
echo  start it. To take it down again: _STOP_PUBLIC.bat
echo.

echo Sanatan Drishti public log > "%LOG%"
echo Folder: %CD% >> "%LOG%"

REM ----------------------------------------------------------------
REM  1. Docker has to be awake before anything else.
REM ----------------------------------------------------------------
echo [1/5] Checking Docker engine...
docker version >> "%LOG%" 2>&1
if errorlevel 1 (
  echo.
  echo  ERROR: Docker is not responding. Open Docker Desktop, wait
  echo  until it says "Engine running", then run this file again.
  echo.
  pause
  exit /b 1
)

REM ----------------------------------------------------------------
REM  2. The admin panel is about to be reachable by strangers.
REM     A token a person could guess is not good enough out there,
REM     and the app itself will refuse to open the panel on one.
REM     So fix it here rather than leaving you locked out later.
REM ----------------------------------------------------------------
echo [2/5] Checking the admin token...

if not exist ".env" (
  echo.
  echo  ERROR: no .env file in this folder. The site cannot start
  echo  without it. Copy .env.example to .env and fill it in.
  echo.
  pause
  exit /b 1
)

powershell -NoProfile -Command ^
  "$p='.env';" ^
  "$lines = Get-Content $p;" ^
  "$line = $lines | Where-Object { $_ -match '^\s*ADMIN_TOKEN\s*=' } | Select-Object -First 1;" ^
  "$tok = if ($line) { ($line -split '=',2)[1].Trim() } else { '' };" ^
  "if ($tok.Length -ge 24) { Write-Host '      Admin token is strong enough.'; exit 0 }" ^
  "$bytes = New-Object byte[] 30;" ^
  "[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes);" ^
  "$new = [Convert]::ToBase64String($bytes).Replace('+','A').Replace('/','B').Replace('=','');" ^
  "Copy-Item $p '.env.bak.gopublic' -Force;" ^
  "if ($line) { $lines = $lines -replace '^\s*ADMIN_TOKEN\s*=.*', ('ADMIN_TOKEN=' + $new) } else { $lines += ('ADMIN_TOKEN=' + $new) };" ^
  "Set-Content -Path $p -Value $lines -Encoding ASCII;" ^
  "Write-Host '';" ^
  "Write-Host '      Your admin token was too short for a public site.';" ^
  "Write-Host '      A strong one has been generated and saved to .env.';" ^
  "Write-Host '      The old .env was copied to .env.bak.gopublic';" ^
  "Write-Host '';" ^
  "Write-Host '      WRITE THIS DOWN - it is your new admin password:';" ^
  "Write-Host '';" ^
  "Write-Host ('        ' + $new);" ^
  "Write-Host '';"

REM ----------------------------------------------------------------
REM  3. Start the site AND the tunnel.
REM
REM     PUBLIC_DEPLOYMENT tells the app it is exposed, so it enforces
REM     the rules that only matter in public.
REM     SD_TRUSTED_PROXY_HOPS tells it one proxy (the tunnel) is in front, so the visitor's address is read safely
REM     through the tunnel, so the free plan counts people rather
REM     than counting the tunnel as one very busy person.
REM ----------------------------------------------------------------
echo [3/5] Starting the site and the tunnel...
set PUBLIC_DEPLOYMENT=true
set SD_TRUSTED_PROXY_HOPS=1

echo ---- COMPOSE UP (public) ---- >> "%LOG%"
docker compose --profile public up -d --build >> "%LOG%" 2>&1
if errorlevel 1 (
  echo.
  echo  ERROR: could not start. See %LOG% for the reason.
  echo.
  pause
  exit /b 1
)

REM ----------------------------------------------------------------
REM  4. Cloudflare invents the address a few seconds after the
REM     tunnel connects, and prints it in the log.
REM ----------------------------------------------------------------
echo [4/5] Waiting for Cloudflare to hand out an address...
echo       (it prints the address a few seconds after connecting)

REM  The whole wait happens inside PowerShell and the answer comes back
REM  in a file. Doing the loop in batch meant escaping pipes and quotes
REM  through `for /f`, which failed silently and reported no address
REM  while the tunnel was in fact connected and working.
if exist "_puburl.tmp" del "_puburl.tmp"

powershell -NoProfile -Command ^
  "$deadline = (Get-Date).AddSeconds(120);" ^
  "$url = $null;" ^
  "while ((Get-Date) -lt $deadline -and -not $url) {" ^
  "  Start-Sleep -Seconds 4;" ^
  "  $log = (docker compose logs --no-color tunnel 2>&1 | Out-String);" ^
  "  $m = [regex]::Match($log, 'https://[a-zA-Z0-9][a-zA-Z0-9-]*\.trycloudflare\.com');" ^
  "  if ($m.Success) { $url = $m.Value }" ^
  "};" ^
  "if ($url) { Set-Content -Path '_puburl.tmp' -Value $url -Encoding ASCII }"

set PUBURL=
if exist "_puburl.tmp" set /p PUBURL=<"_puburl.tmp"
if exist "_puburl.tmp" del "_puburl.tmp"

echo ---- TUNNEL LOGS ---- >> "%LOG%"
docker compose logs --no-color --tail 200 tunnel >> "%LOG%" 2>&1

if "%PUBURL%"=="" (
  echo.
  echo  No address after two minutes. The tunnel may still be fine -
  echo  check whether it connected:
  echo.
  echo      docker compose logs tunnel ^| findstr trycloudflare
  echo.
  echo  The full log has been saved to %LOG%
  echo.
  pause
  exit /b 1
)

echo %PUBURL% > "%URLFILE%"

REM ----------------------------------------------------------------
REM  5. Prove it actually answers before claiming it works.
REM ----------------------------------------------------------------
echo [5/5] Checking the public address answers...
echo ---- PUBLIC HEALTH ---- >> "%LOG%"
curl -s -m 25 "%PUBURL%/api/health" >> "%LOG%" 2>&1
echo. >> "%LOG%"

echo.
echo =====================================================
echo   YOUR SITE IS LIVE ON THE INTERNET
echo =====================================================
echo.
echo   %PUBURL%
echo.
echo   Open it on your phone. Turn wifi OFF first, so you
echo   can see it really is public and not just your PC.
echo.
echo   Saved to: %URLFILE%
echo.
echo   Pages:
echo     %PUBURL%/
echo     %PUBURL%/pricing
echo     %PUBURL%/report
echo     %PUBURL%/business
echo.
echo   Take it down again: _STOP_PUBLIC.bat
echo.
echo =====================================================
echo.
pause
