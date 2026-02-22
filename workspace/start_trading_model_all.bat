@echo off
setlocal EnableExtensions

set "ROOT_DIR=D:\multAgent"
set "WORKSPACE_DIR=%ROOT_DIR%\workspace"
set "ENV_FILE=%ROOT_DIR%\.env"
set "MONITOR_DEFAULT_PORT=8899"
set "STOP_OLD=1"

if /I "%~1"=="--no-stop" set "STOP_OLD=0"

if not exist "%WORKSPACE_DIR%" (
  echo [ERROR] Workspace not found: %WORKSPACE_DIR%
  exit /b 1
)

if not exist "%WORKSPACE_DIR%\scripts\core\liquidity_lab.py" (
  echo [ERROR] Missing file: %WORKSPACE_DIR%\scripts\core\liquidity_lab.py
  exit /b 1
)
if not exist "%WORKSPACE_DIR%\scripts\core\trade_bot.py" (
  echo [ERROR] Missing file: %WORKSPACE_DIR%\scripts\core\trade_bot.py
  exit /b 1
)
if not exist "%WORKSPACE_DIR%\scripts\dashboard\monitor_server.py" (
  echo [ERROR] Missing file: %WORKSPACE_DIR%\scripts\dashboard\monitor_server.py
  exit /b 1
)

if not exist "%ENV_FILE%" (
  echo [ERROR] Missing .env file: %ENV_FILE%
  echo Required keys:
  echo   BITGET_API_KEY
  echo   BITGET_SECRET_KEY
  echo   BITGET_PASSPHRASE
  exit /b 1
)

findstr /B /I "BITGET_API_KEY=" "%ENV_FILE%" >nul || (
  echo [ERROR] BITGET_API_KEY not found in %ENV_FILE%
  exit /b 1
)
findstr /B /I "BITGET_SECRET_KEY=" "%ENV_FILE%" >nul || (
  echo [ERROR] BITGET_SECRET_KEY not found in %ENV_FILE%
  exit /b 1
)
findstr /B /I "BITGET_PASSPHRASE=" "%ENV_FILE%" >nul || (
  echo [ERROR] BITGET_PASSPHRASE not found in %ENV_FILE%
  exit /b 1
)

if exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
  set "PYTHON_EXE=%ROOT_DIR%\.venv\Scripts\python.exe"
) else (
  set "PYTHON_EXE=python"
)

"%PYTHON_EXE%" --version >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Python not found: %PYTHON_EXE%
  exit /b 1
)

if not defined MONITOR_PORT set "MONITOR_PORT=%MONITOR_DEFAULT_PORT%"
set "PYTHONIOENCODING=utf-8"
set "PYTHONPATH=%ROOT_DIR%"

echo [OPENCLAW] ROOT_DIR=%ROOT_DIR%
echo [OPENCLAW] WORKSPACE_DIR=%WORKSPACE_DIR%
echo [OPENCLAW] PYTHON_EXE=%PYTHON_EXE%
echo [OPENCLAW] MONITOR_PORT=%MONITOR_PORT%
echo [OPENCLAW] STOP_OLD=%STOP_OLD%
echo.

if "%STOP_OLD%"=="1" (
  echo [OPENCLAW] Stopping old service processes...
  call :StopByPattern "workspace\scripts\core\liquidity_lab.py" "Liquidity Lab"
  call :StopByPattern "workspace\scripts\core\trade_bot.py" "Trade Bot"
  call :StopByPattern "workspace\scripts\dashboard\monitor_server.py" "Monitor Server"
  call :StopByPattern "workspace\scripts\_archive\market_predictor.py" "Market Predictor"
  call :StopByPattern "workspace\scripts\_archive\prediction_server.py" "Prediction Server"
)

echo.
echo [OPENCLAW] Starting Liquidity Lab...
start "OPENCLAW Liquidity Lab" cmd /k "cd /d %ROOT_DIR% && \"%PYTHON_EXE%\" workspace\scripts\core\liquidity_lab.py"

echo [OPENCLAW] Starting Trade Bot...
start "OPENCLAW Trade Bot" cmd /k "cd /d %ROOT_DIR% && \"%PYTHON_EXE%\" workspace\scripts\core\trade_bot.py"

echo [OPENCLAW] Starting Monitor Server...
start "OPENCLAW Monitor Server" cmd /k "cd /d %ROOT_DIR% && \"%PYTHON_EXE%\" workspace\scripts\dashboard\monitor_server.py"

echo.
echo [OPENCLAW] All core services started.
echo [OPENCLAW] Dashboard: http://localhost:%MONITOR_PORT%/
start "" "http://localhost:%MONITOR_PORT%/"

exit /b 0

:StopByPattern
set "STOP_PATTERN=%~1"
set "STOP_LABEL=%~2"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$pattern='%STOP_PATTERN%'; $label='%STOP_LABEL%'; $targets = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine -like ('*' + $pattern + '*') }; if ($targets) { $ids = $targets | Select-Object -ExpandProperty ProcessId; Write-Host ('[OPENCLAW] Stopping old ' + $label + ' PID(s): ' + ($ids -join ', ')); foreach ($id in $ids) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue } Start-Sleep -Milliseconds 300 } else { Write-Host ('[OPENCLAW] No old ' + $label + ' process found.') }"
goto :eof
